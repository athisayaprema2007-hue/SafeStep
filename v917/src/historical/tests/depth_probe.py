#!/usr/bin/env python3
"""Tape-check helper (2026-11-14): measure the DEPTH MODEL directly, independent of object detection.
capture: grab N raw camera frames (SafeStep must be stopped: it holds the camera), run the same TensorRT depth
         engine, save raw frame + depth maps to OUT/<tag>/.
measure: for a hand-drawn box (frame pixels x1 y1 x2 y2) around the test object, the same object_depth() the demo
         uses (nearest cluster, no floor map), per depth map -> median and spread.
usage: depth_probe.py capture TAG [--n 12]
       depth_probe.py measure TAG x1 y1 x2 y2"""
import importlib.util
import json
import os
import sys
import time

import cv2
import numpy as np

HERE = os.path.expanduser("~/safestep/dev_v77")
sys.path.insert(0, HERE)
import depth_est as de  # noqa: E402

OUT = os.path.join(HERE, "logs", "tape_probe")
ENG = os.path.expanduser("~/safestep/models/depth/da2_metric_indoor_s_518x294_fp16.engine")
mode, tag = sys.argv[1], sys.argv[2]
d = os.path.join(OUT, tag)

if mode == "capture":
    n = int(sys.argv[sys.argv.index("--n") + 1]) if "--n" in sys.argv else 12
    spec = importlib.util.spec_from_file_location("demo_v77", os.path.join(HERE, "detect_demo.py"))
    demo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(demo)
    eng = demo.TRTDetector(ENG)
    cap = cv2.VideoCapture(0, cv2.CAP_V4L2)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
    for _ in range(15):                               # let exposure settle
        cap.read()
    os.makedirs(d, exist_ok=True)
    meta = []
    for i in range(n):
        ok, fr = cap.read()
        if not ok:
            sys.exit("camera read failed")
        small = cv2.resize(fr, (eng.in_w, eng.in_h), interpolation=cv2.INTER_AREA)
        z = np.asarray(eng.infer(de.preprocess(small)), np.float32).reshape(eng.in_h, eng.in_w)
        np.save(os.path.join(d, f"depth_{i:02d}.npy"), z)
        if i == 0:
            cv2.imwrite(os.path.join(d, "frame.jpg"), fr)
        meta.append({"i": i, "wall": time.strftime("%H:%M:%S"), "shape": list(fr.shape)})
        time.sleep(0.25)
    cap.release()
    json.dump(meta, open(os.path.join(d, "meta.json"), "w"))
    print(f"captured {n} depth maps -> {d}")
else:
    box = tuple(int(v) for v in sys.argv[3:7])
    zs = []
    for f in sorted(x for x in os.listdir(d) if x.startswith("depth_")):
        z, info = de.object_depth(np.load(os.path.join(d, f)), box, 1280, 720, None)
        if z is not None:
            zs.append(z)
    if not zs:
        sys.exit("no valid estimate in that box")
    print(f"{tag}: box {box} -> median {np.median(zs):.3f} m over {len(zs)} maps, "
          f"spread p10-p90 {np.percentile(zs, 90) - np.percentile(zs, 10):.3f} m")
