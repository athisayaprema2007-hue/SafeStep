#!/usr/bin/env python3
"""Diagnostic (read-only; hooks the tracker from outside, changes no SafeStep file).
Replays a recording through a demo module and logs, in a time window:
  REVIVE    a lost track continued by a new detection: overlap, labels, frames lost, camera motion during the gap,
            and whether the revived track carried "already warned" (alerted) with it
  SUPPRESS  every suppression, with the earlier warning(s) in memory it matched (track id, label, box)
  ALERT     every warning
usage: revive_trace.py CLIP --module detect_demo.py --to-wall HH:MM:SS --window FROM TO"""
import argparse
import importlib.util
import json
import os
import sys

import cv2

ap = argparse.ArgumentParser()
ap.add_argument("clip")
ap.add_argument("--module", default=os.path.expanduser("~/safestep/dev_v76/detect_demo.py"))
ap.add_argument("--from-wall", default="00:00:00")
ap.add_argument("--to-wall", default="99:99:99")
ap.add_argument("--window", nargs=2, default=["00:00:00", "99:99:99"])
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
WALL, IN_WIN = [""], [False]
lost_motion = {}          # track id -> camera motion (px, above a 2 px/frame deadband) since it was lost
orig_update = tr.update


def update(*args):
    lost_before = {e[0].id: (list(e[0].box), e[0].cls, e[0].alerted, e[1]) for e in getattr(tr, "lost", [])}
    n_log = len(getattr(tr, "revive_log", []))
    res = orig_update(*args)
    alive = {t.id: t for t in tr.tracks}
    for tid, (box, cls, alerted, f_lost) in lost_before.items():
        if tid in alive and alive[tid].missed == 0 and IN_WIN[0]:
            t = alive[tid]
            print(f"{WALL[0]} REVIVE #{tid} {d.LABELS[cls]} -> det {d.LABELS[t.labels[-1][0]]} IoU {d.iou(box, t.box):.2f} "
                  f"lost {tr.frame_no - f_lost} frames, camera moved {lost_motion.get(tid, 0):.0f} px meanwhile; "
                  f"carries alerted={int(t.alerted)}; old box {box} -> new box {list(t.box)}")
    for e in getattr(tr, "revive_log", [])[n_log:]:
        if e[1] != e[2] and IN_WIN[0]:
            print(f"{WALL[0]} UNCERTAIN lost #{e[1]} matched again after the camera moved {e[4]} px (IoU {e[3]}): "
                  f"new identity #{e[2]}, does NOT carry 'already warned'")
    return res


tr.update = update
for name, mono, wall in frames:
    WALL[0] = wall
    IN_WIN[0] = a.window[0] <= wall[:8] <= a.window[1]
    frame = cv2.imread(os.path.join(a.clip, name))
    if frame is None:
        continue
    chw, s, px, py = d.letterbox(frame, det.in_w, det.in_h)
    dets = d.postprocess(det.infer(chw), s, px, py, 0.40, 0.45, W, H)
    dx, dy, _ = motion.update(frame)
    step = (abs(dx) + abs(dy)) if (abs(dx) + abs(dy)) > 2.0 else 0.0
    for e in getattr(tr, "lost", []):
        lost_motion[e[0].id] = lost_motion.get(e[0].id, 0.0) + step
    lab, ran = fs.update(frame)
    if ran:
        floor_cands, _ = fo.floor_candidates(lab, region, W, H, [x[:4] for x in dets], near_frac=0.6)
    elif dx or dy:
        floor_cands = [(*d.ObstacleFilter._shift(c[:4], dx, dy), c[4], c[5]) for c in floor_cands]
    alert = flt.update(dets + floor_cands, mono, (dx, dy), frame)
    for t_, tid, lab_, why in flt.suppress_log:
        if IN_WIN[0]:
            t = next((x for x in tr.tracks if x.id == tid), None)
            mem = [(m[3], d.LABELS[m[0]], [int(v) for v in m[1]]) for m in flt.memory
                   if t is not None and (d.iou(m[1], t.box) >= 0.3 or d.contained(t.box, m[1]) >= 0.5
                                         or d.contained(m[1], t.box) >= 0.5)]
            print(f"{wall} SUPPRESS #{tid} {lab_} box={list(t.box) if t else '?'}: {why}\n"
                  f"          matching memory entries (track, label, box now): {mem}")
    flt.suppress_log.clear()
    if alert and IN_WIN[0]:
        print(f"{wall} ALERT  #{alert.id} {d.LABELS[alert.cls]} box={list(alert.box)}")
