#!/usr/bin/env python3
"""Diagnostic (read-only): replay a recording through a demo module and print, for EVERY frame in a window, each
live track overlapping an area of interest: label, confidence, box, in-path status and reason, the filter's decision,
how it was confirmed (v7.5 6/8 frames, or the v7.6 detection-evidence rule), plus warnings and suppressions.
usage: decision_trace.py CLIP --module detect_demo.py --to-wall HH:MM:SS --window FROM TO [--area x1 y1 x2 y2]"""
import argparse
import importlib.util
import json
import os
import sys

import cv2

ap = argparse.ArgumentParser()
ap.add_argument("clip")
ap.add_argument("--module", default=os.path.expanduser("~/safestep/dev_v76/detect_demo.py"))
ap.add_argument("--to-wall", default="99:99:99")
ap.add_argument("--window", nargs=2, required=True)
ap.add_argument("--area", nargs=4, type=int, default=[0, 0, 1280, 720])
ap.add_argument("--config", default=os.path.expanduser("~/safestep/config/label_naming.json"))
a = ap.parse_args()
sys.path.insert(0, os.path.dirname(a.module))
sys.path.insert(0, os.path.expanduser("~/safestep/floor"))
spec = importlib.util.spec_from_file_location("demo_under_test", a.module)
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)
import floor_obstacles as fo   # noqa: E402

frames = [l.split() for l in open(os.path.join(a.clip, "frames.txt")) if not l.startswith("#")]
frames = [(n, float(m), w) for n, m, w in frames if w[:8] <= a.to_wall]
det = d.TRTDetector(os.path.expanduser("~/safestep/models/yolo11n_fp16.engine"))
naming = {"history": 15}
if os.path.exists(a.config):
    naming.update({k: v for k, v in json.load(open(a.config)).items() if not k.startswith("_")})
d.LABEL_HISTORY = int(naming["history"])
first = cv2.imread(os.path.join(a.clip, frames[0][0]))
H, W = first.shape[:2]
cor = d.Corridor("0.30,0.70,0.42,0.58,0.45", W, H)
flt = d.ObstacleFilter(cor)
motion = d.MotionEstimator(W, H)
fs = fo.FloorSeg(d.TRTDetector, os.path.expanduser("~/safestep/models/segformer_b0_ade_floor_512x288_fp16.engine"),
                 every=2)
fs.update(first)
region = fo.corridor_region(cor.poly, W, H, *fs.lab.shape)
floor_cands = []
x1a, y1a, x2a, y2a = a.area


def overlaps(b):
    return b[0] < x2a and b[2] > x1a and b[1] < y2a and b[3] > y1a


for name, mono, wall in frames:
    frame = cv2.imread(os.path.join(a.clip, name))
    if frame is None:
        continue
    chw, s, px, py = d.letterbox(frame, det.in_w, det.in_h)
    dets = d.postprocess(det.infer(chw), s, px, py, 0.40, 0.45, W, H)
    dx, dy, _ = motion.update(frame)
    lab, ran = fs.update(frame)
    if ran:
        floor_cands, _ = fo.floor_candidates(lab, region, W, H, [x[:4] for x in dets], near_frac=0.6)
    elif dx or dy:
        floor_cands = [(*d.ObstacleFilter._shift(c[:4], dx, dy), c[4], c[5]) for c in floor_cands]
    alert = flt.update(dets + floor_cands, mono, (dx, dy), frame)
    if not (a.window[0] <= wall[:12] <= a.window[1]):
        flt.suppress_log.clear() if hasattr(flt, "suppress_log") else None
        continue
    for t in flt.tracker.tracks:
        if t.missed or not overlaps(t.box):
            continue
        inside, why = flt.status.get(t.id, (None, ""))
        ev = sum(1 for ts, i in getattr(t, "evidence", []) if i and mono - ts <= getattr(flt, "persist_s", 0))
        print(f"{wall} #{t.id:<4} {d.LABELS[t.cls]:<19} det={d.LABELS[t.labels[-1][0]]:<12} conf={t.labels[-1][1]:.2f} "
              f"box={list(t.box)} {'IN ' if inside else 'out'} 6/8={sum(t.inside)} ev={ev} alerted={int(t.alerted)} "
              f"| {why[:45]} | {flt.decision.get(t.id, '')[:60]}")
    for st in getattr(flt, "suppress_log", []):
        print(f"{wall} SUPPRESS #{st[1]} {st[2]}: {st[3][:110]}")
    if hasattr(flt, "suppress_log"):
        flt.suppress_log.clear()
    if alert:
        print(f"{wall} >>> ALERT #{alert.id} {d.LABELS[alert.cls]} box={list(alert.box)} "
              f"confirmed by {'6/8 frames' if sum(alert.inside) >= flt.need else 'detection evidence (v7.6)'} | "
              f"{flt.last_repeat[0]}: {flt.last_repeat[1][:70]}")
