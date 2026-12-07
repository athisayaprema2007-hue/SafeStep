#!/usr/bin/env python3
"""Can two objects ever COMPETE for a warning in the v7.8 filter? Synthetic detections through the REAL
ObstacleFilter (CPU, no camera/GPU, no sound). Stationary camera, 15 fps.
S1 both appear on the same frame, detected every frame
S2 both appear together, each detection missed with probability p (flicker), 300 trials per p
S3 the object positions are SWAPPED after the first warnings (objects removed 3 s, then put back swapped)
S4 like S3 but the camera is covered for 3 s (no detections at all) and both reappear on the same frame
S5 'reveal': person steps away -> both appear on the same frame, after a warning for something else 0.5 s before"""
import importlib.util
import os
import random

import numpy as np

spec = importlib.util.spec_from_file_location("d", os.path.expanduser("~/safestep/dev_v78/detect_demo.py"))
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)
W, H, FPS = 1280, 720, 15.0
NEAR = (540, 500, 740, 660)      # nearer object: lower base, wider
FAR = (590, 400, 690, 520)       # farther object
CHAIR, BAG = d.LABELS.index("chair"), d.LABELS.index("handbag")
frame = np.zeros((H, W, 3), np.uint8)


def new_filter(log):
    f = d.ObstacleFilter(d.Corridor("0.30,0.70,0.42,0.58,0.45", W, H))
    f.prio_hook = lambda cands, t, cov, now: log.append((round(now, 2), [c.id for c in cands], t.id)) or None
    return f


def det(box, cls, conf=0.8):
    return (*box, cls, conf)


def run(schedule, seconds, p_miss=0.0, rng=None):
    """schedule(t) -> list of (box, cls) visible at time t. Returns (alerts, selections)."""
    log, alerts = [], []
    f = new_filter(log)
    for i in range(int(seconds * FPS)):
        t = 100.0 + i / FPS
        dets = [det(b, c) for b, c in schedule(t) if not (rng and rng.random() < p_miss)]
        a = f.update(dets, t, (0.0, 0.0), frame)
        if a:
            alerts.append((round(t - 100, 2), a.id, d.LABELS[int(a.cls)], tuple(a.box)))
    return alerts, log


both = lambda t: [(NEAR, CHAIR), (FAR, BAG)]                       # noqa: E731
al, sel = run(both, 10)
print("S1 same frame, no misses: alerts", al, "| selections (time, candidate ids, chosen):", sel)

for p in (0.05, 0.1, 0.2):
    rng = random.Random(1)
    contested = 0
    for _ in range(300):
        al, sel = run(both, 4, p_miss=p, rng=rng)
        contested += any(len(s[1]) >= 2 for s in sel)
    print(f"S2 both appear together, miss prob {p}: contested in {contested}/300 trials")


def swap(t):
    if t < 110:
        return [(NEAR, CHAIR), (FAR, BAG)]
    if t < 113:
        return []
    return [(NEAR, BAG), (FAR, CHAIR)]


al, sel = run(swap, 30)
print("S3 swap after warnings (removed 3 s): alerts", al, "| selections", sel)


def swap_same_class(t):
    if t < 110:
        return [(NEAR, CHAIR), (FAR, CHAIR)]
    if t < 113:
        return []
    return [(FAR, CHAIR), (NEAR, CHAIR)]


al, sel = run(swap_same_class, 30)
print("S3b swap, both the same class: alerts", al, "| selections", sel)


def moved_new_spots(t):
    if t < 110:
        return [(NEAR, CHAIR), (FAR, BAG)]
    if t < 113:
        return []
    return [((480, 520, 660, 690), BAG), ((640, 410, 740, 530), CHAIR)]   # different places, not swapped


al, sel = run(moved_new_spots, 30)
print("S3c objects put back at NEW places: alerts", al, "| selections", sel)
PERSON = d.LABELS.index("person")


def reveal(t):
    if t < 103:
        return [((450, 80, 830, 715), PERSON)]
    return [(NEAR, CHAIR), (FAR, BAG)]


al, sel = run(reveal, 10)
print("S5 person (warned) steps away, both revealed together: alerts", al, "| selections", sel)
