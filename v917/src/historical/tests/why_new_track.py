#!/usr/bin/env python3
"""Diagnostic (read-only, changes no SafeStep file): replay a recording through a demo module and log WHY the
tracker starts a new track for an object it was already following, and why tracks are deleted.
For every new track overlapping an earlier one (IoU > 0.3), one reason is printed:
  DELETED   the earlier track was dropped after > max_missed frames without a detection (a detection gap)
  TAKEN     the earlier track was alive but already matched to another box in this same frame
            (two boxes for one object, e.g. two labels or YOLO + floor model)
  BARRIER   the earlier track is from the other source (floor model vs YOLO): never cross-matched by design
  LOW-IOU   the earlier track was free but the overlap was below the threshold (same label 0.3 / other label 0.5)
usage: why_new_track.py CLIP --module detect_demo.py --from-wall HH:MM:SS --to-wall HH:MM:SS [--area x1 y1 x2 y2]"""
import argparse
import collections
import importlib.util
import json
import os
import sys

import cv2

ap = argparse.ArgumentParser()
ap.add_argument("clip")
ap.add_argument("--module", default=os.path.expanduser("~/safestep/proto_v75/detect_demo.py"))
ap.add_argument("--from-wall", default="00:00:00")
ap.add_argument("--to-wall", default="99:99:99")
ap.add_argument("--area", nargs=4, type=int, default=[350, 300, 1150, 720], help="only report objects whose box "
                "centre lies in this pixel area")
ap.add_argument("--config", default=os.path.expanduser("~/safestep/config/label_naming.json"))
a = ap.parse_args()

sys.path.insert(0, os.path.dirname(a.module))
sys.path.insert(0, os.path.expanduser("~/safestep/floor"))
spec = importlib.util.spec_from_file_location("demo_under_test", a.module)
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)
import floor_obstacles as fo   # noqa: E402

frames = [l.split() for l in open(os.path.join(a.clip, "frames.txt")) if not l.startswith("#")]
frames = [(n, float(m), w) for n, m, w in frames if a.from_wall <= w[:8] <= a.to_wall]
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
tr = flt.tracker
x1a, y1a, x2a, y2a = a.area


def in_area(b):
    cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    return x1a <= cx <= x2a and y1a <= cy <= y2a


gone = {}            # id -> (last box, cls, hits, last wall, alerted)
counts = collections.Counter()
orig_update = tr.update
WALL = [""]


def update(dets):
    before = {t.id: t for t in tr.tracks}
    snap = {t.id: (list(t.box), t.cls, t.missed) for t in tr.tracks}
    next_id = tr.next_id
    res = orig_update(dets)
    after = {t.id: t for t in tr.tracks}
    matched_now = {t.id for t in tr.tracks if t.missed == 0 and t.id < next_id}
    for tid in set(before) - set(after):                       # deleted this frame
        t = before[tid]
        gone[tid] = (list(t.box), t.cls, t.hits, WALL[0], t.alerted)
        if in_area(t.box):
            counts["deleted"] += 1
            print(f"{WALL[0]} DELETE #{tid} {d.LABELS[t.cls]} after {t.hits} hits, "
                  f"{'ALERTED' if t.alerted else 'NOT alerted'}: no detection for > {tr.max_missed} frames")
    for t in tr.tracks:
        if t.id < next_id or not in_area(t.box):
            continue
        cands = [(d.iou(t.box, b), tid, c, m, "alive") for tid, (b, c, m) in snap.items()]
        cands += [(d.iou(t.box, g[0]), tid, g[1], None, "gone") for tid, g in gone.items() if tid not in snap]
        cands = [c for c in cands if c[0] > 0.3]
        if not cands:
            counts["new object"] += 1
            print(f"{WALL[0]} NEW    #{t.id} {d.LABELS[t.cls]} box={list(t.box)}: no earlier track here")
            continue
        v, pid, pcls, pmissed, state = max(cands)
        if state == "gone":
            why = f"DELETED   earlier #{pid} ({d.LABELS[pcls]}) was dropped at {gone[pid][3]} after {gone[pid][2]} hits"
        elif (pcls >= 80) != (t.cls >= 80):
            why = f"BARRIER   earlier #{pid} ({d.LABELS[pcls]}) is from the other source (floor vs YOLO)"
        elif pid in matched_now:
            why = (f"TAKEN     earlier #{pid} ({d.LABELS[pcls]}) already took another box this frame "
                   f"(two boxes for one object)")
        else:
            th = tr.iou_th if pcls == t.cls else tr.cross_iou
            why = f"LOW-IOU   earlier #{pid} ({d.LABELS[pcls]}) overlap {v:.2f} <= threshold {th}"
        counts[why.split()[0]] += 1
        print(f"{WALL[0]} NEW    #{t.id} {d.LABELS[t.cls]} (IoU {v:.2f} with #{pid}): {why}")
    return res


tr.update = update
for name, mono, wall in frames:
    WALL[0] = wall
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
    if alert and in_area(alert.box):
        print(f"{wall} ALERT  #{alert.id} {d.LABELS[alert.cls]}")
print("SUMMARY", dict(counts))
