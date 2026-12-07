#!/usr/bin/env python3
"""FP16 TensorRT engine vs FP32 ONNX (onnxruntime CPU) on real development frames: same preprocessing, compare maps."""
import glob, os, sys, time
import cv2, numpy as np, onnxruntime as ort
sys.path.insert(0, os.path.expanduser("~/safestep/dev_v77"))
import importlib.util
spec = importlib.util.spec_from_file_location("dd", os.path.expanduser("~/safestep/dev_v77/detect_demo.py"))
d = importlib.util.module_from_spec(spec); spec.loader.exec_module(d)
import depth_est as de
M = os.path.expanduser("~/safestep/models/depth/da2_metric_indoor_s_518x294")
eng = d.TRTDetector(M + "_fp16.engine")
sess = ort.InferenceSession(M + ".onnx", providers=["CPUExecutionProvider"])
picks = []
for clip in ("20261113-164547", "20261112-112535", "20261111-201317"):
    fs = sorted(glob.glob(os.path.expanduser(f"~/safestep/recordings/{clip}/*.jpg")))
    picks += [fs[int(len(fs) * q)] for q in (0.2, 0.5, 0.8)]
for f in picks:
    img = cv2.imread(f)
    small = cv2.resize(img, (eng.in_w, eng.in_h), interpolation=cv2.INTER_AREA)
    x = de.preprocess(small)
    a = np.array(eng.infer(x), np.float32).reshape(eng.in_h, eng.in_w)
    t = time.time(); b = sess.run(None, {"images": x[None]})[0].reshape(eng.in_h, eng.in_w); cpu = time.time() - t
    rel = np.abs(a - b) / np.maximum(b, 0.1)
    print(f"{os.path.basename(os.path.dirname(f))}/{os.path.basename(f)}: fp32 range {b.min():.2f}-{b.max():.2f} m, "
          f"median {np.median(b):.2f}; fp16 NaN {int(np.isnan(a).sum())}; rel diff median {np.median(rel):.2%} "
          f"p99 {np.percentile(rel, 99):.2%} max {rel.max():.1%} (cpu fp32 {cpu:.1f} s)")
