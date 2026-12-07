#!/usr/bin/env python3
"""Diagnostic (read-only): per frame, did the LIVE run's detector see the object, and does the detector see it on
the SAVED (JPEG) frame? Live = the demo's --label-log (YOLO tracks with a detection this frame, aligned by the
monotonic timestamp). Replay = YOLO run again on the recorded JPEG. Same frames, same timestamps.
usage: live_vs_replay.py CLIP LABEL_LOG --from HH:MM:SS.s --to HH:MM:SS.s --box x1 y1 x2 y2"""
import argparse
import importlib.util
import json
import os

import cv2

ap = argparse.ArgumentParser()
ap.add_argument("clip")
ap.add_argument("label_log")
ap.add_argument("--from", dest="t_from", required=True)
ap.add_argument("--to", dest="t_to", required=True)
ap.add_argument("--box", nargs=4, type=int, required=True)
ap.add_argument("--module", default=os.path.expanduser("~/safestep/proto_v75/detect_demo.py"))
a = ap.parse_args()
spec = importlib.util.spec_from_file_location("demo_under_test", a.module)
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)
det = d.TRTDetector(os.path.expanduser("~/safestep/models/yolo11n_fp16.engine"))
frames = [l.split() for l in open(os.path.join(a.clip, "frames.txt")) if not l.startswith("#")]
frames = [(n, float(m), w) for n, m, w in frames if a.t_from <= w <= a.t_to]
live = {}
for l in open(a.label_log):
    r = json.loads(l)
    if d.iou(r["box"], a.box) > 0.5:
        live.setdefault(round(r["t"], 2), []).append((r["frame_label"], r["conf"]))
both = live_only = replay_only = neither = 0
line_l, line_r = "", ""
conf_pairs = []
for name, mono, wall in frames:
    img = cv2.imread(os.path.join(a.clip, name))
    chw, s, px, py = d.letterbox(img, det.in_w, det.in_h)
    dets = d.postprocess(det.infer(chw), s, px, py, 0.40, 0.45, img.shape[1], img.shape[0])
    rp = [(d.LABELS[x[4]], round(x[5], 2)) for x in dets if d.iou(x[:4], a.box) > 0.5]
    lv = live.get(round(mono, 2)) or live.get(round(mono - 0.01, 2)) or live.get(round(mono + 0.01, 2))
    line_l += "L" if lv else "."
    line_r += "R" if rp else "."
    if lv and rp:
        both += 1
        conf_pairs.append((lv[0][1], max(c for _, c in rp)))
    elif lv:
        live_only += 1
    elif rp:
        replay_only += 1
    else:
        neither += 1
n = len(frames)
print(f"{n} frames {a.t_from}-{a.t_to}: live saw it in {both + live_only}, replay (JPEG) in {both + replay_only}; "
      f"both {both}, live only {live_only}, replay only {replay_only}, neither {neither}")
for k in range(0, n, 85):
    print("  live  ", line_l[k:k + 85])
    print("  replay", line_r[k:k + 85])
if conf_pairs:
    import statistics as st
    diffs = [r - l for l, r in conf_pairs]
    print(f"confidence where both saw it: live median {st.median(l for l, _ in conf_pairs):.2f}, replay median "
          f"{st.median(r for _, r in conf_pairs):.2f}, replay - live median {st.median(diffs):+.3f}")
