#!/usr/bin/env python3
"""v7.6 DEV regression tests: confirmation that survives detection gaps and label changes (synthetic detections,
15 fps, 1280x720, the demo's corridor). Each case runs through v7.5 (proto_v75) AND v7.6 (dev_v76)."""
import importlib.util
import os
import sys

sys.path.insert(0, os.path.expanduser("~/safestep/floor"))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


v75 = load("v75", os.path.expanduser("~/safestep/proto_v75/detect_demo.py"))
v76 = load("v76", os.path.expanduser("~/safestep/dev_v76/detect_demo.py"))
W, H, FPS, T0 = 1280, 720, 15.0, 1000.0
BED, UMBRELLA, FRIDGE, FLOOR = 59, 25, 72, 80
fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{info}]"), flush=True)
    fails += 0 if cond else 1


def run(mod, frames, **kw):
    """frames: list of detection lists (x1, y1, x2, y2, cls, conf) per frame -> [(time, track id, cls, box)]"""
    flt = mod.ObstacleFilter(mod.Corridor("0.30,0.70,0.42,0.58,0.45", W, H), **kw)
    alerts = []
    for k, dets in enumerate(frames):
        a = flt.update(dets, T0 + k / FPS)            # T0: real clocks never start at 0 (1 s warning gap)
        if a:
            alerts.append((round(k / FPS, 2), a.id, a.cls, a.box, list(a.labels)))
    return alerts, flt


PILLOW = (450, 420, 830, 705)
labels = [BED, UMBRELLA, BED, FLOOR, BED, UMBRELLA, BED]

# 1. The owner's failure mode (pillow, 2026-11-13 16:50): the detector sees the object only every 3rd-4th frame
#    (tracks got 6-8 detections over 2-3 s) with gaps > 10 frames, labels changing. Deterministic pattern.
import random
rng = random.Random(7)
frames, gap = [], 0
for k in range(225):                                   # 15 s
    if gap > 0:
        gap -= 1
        frames.append([])
        continue
    if rng.random() < 0.06:                            # occasional long gap (12-16 frames) -> track deleted
        gap = rng.randint(12, 16)
    frames.append([(*PILLOW, labels[k % len(labels)], 0.5)] if rng.random() < 0.32 else [])
n_det = sum(1 for f in frames if f)
frames_case1 = list(frames)
a75, f75 = run(v75, frames)
a76, f76 = run(v76, frames)
check(f"1a object seen in {n_det}/225 frames (about 1 in 5), gaps > 10 frames, labels changing: v7.5 warns at "
      f"{a75[0][0] if a75 else 'NEVER (15 s)'}, v7.6 at {a76[0][0] if a76 else 'NEVER'} s (want: v7.6 warns, "
      f"earlier than v7.5)", bool(a76) and (not a75 or a76[0][0] < a75[0][0]), (a75[:1], a76[:1]))
for ps in (2.0, 2.5):
    a_ps, _ = run(v76, frames, persist_s=ps)
    print(f"INFO 1a with a {ps} s confirmation window: v7.6 warns at {a_ps[0][0] if a_ps else 'NEVER'} s")
check(f"1b v7.6 warns it ONCE (not again after each gap): {len(a76)} warning(s); tracks revived: {f76.tracker.revived}",
      len(a76) == 1 and f76.tracker.revived >= 5, (len(a76), f76.tracker.revived))
if a76:
    txt, why = v76.spoken_text(a76[0][4], a76[0][2], 0.6, 0.7, {}, 10)
    check(f"1c uncertain name -> generic warning: says {txt!r} ({why})", txt == v76.GENERIC, (txt, why))

# 2. Label changes WITHOUT gaps: the tracker already follows the object (v7.5 and v7.6 the same)
frames = [[(*PILLOW, [BED, UMBRELLA, FRIDGE][k % 3], 0.5)] for k in range(45)]
a75, _ = run(v75, frames)
a76, _ = run(v76, frames)
check(f"2 label flicker every frame, no gaps: v7.5 {a75[0][0] if a75 else 'NEVER'} s, v7.6 "
      f"{a76[0][0] if a76 else 'NEVER'} s (both 0.33 s = 6 frames, unchanged)",
      a75 and a76 and a75[0][0] == a76[0][0] and len(a76) == 1, (a75, a76))

# 3. Two separate objects side by side, both with gaps: never merged, both warned
A, B = (430, 470, 610, 705), (660, 470, 850, 705)
frames = []
for k in range(120):
    dets = []
    if k % 17 < 8:
        dets.append((*A, BED, 0.5))
    if (k + 6) % 17 < 8:
        dets.append((*B, UMBRELLA, 0.5))
    frames.append(dets)
a76, f76 = run(v76, frames)
ids = {x[1] for x in a76}
boxes = {x[3] for x in a76}
check(f"3 two objects side by side: v7.6 warned {len(a76)} times, track ids {sorted(ids)} (want 2 different objects)",
      len(a76) == 2 and len(ids) == 2 and boxes == {A, B}, a76)

# 4. A new hazard appears while the first is still there: still warned
frames = []
C = (520, 330, 700, 450)                               # a different place inside the corridor (59 % of its width)
for k in range(150):
    dets = [(*PILLOW, BED, 0.6)]
    if k >= 75:
        dets.append((*C, 0, 0.7))                      # a person appears at 5 s
    frames.append(dets)
a76, _ = run(v76, frames)
check(f"4 new hazard while the first is still in view: warnings at {[x[0] for x in a76]} s (want 2, the second "
      f"about 5.4 s)", len(a76) == 2 and 5.0 <= a76[1][0] <= 6.5, a76)

# 5. False-warning guard: brief or sparse spurious detections are NOT confirmed
frames = [[(*PILLOW, BED, 0.45)] if k % 8 == 0 else [] for k in range(90)]          # 1 frame every 0.53 s
a76s, _ = run(v76, frames)
for ps in (2.0, 2.5):
    for every in (8, 6, 5):
        f_sp = [[(*PILLOW, BED, 0.45)] if k % every == 0 else [] for k in range(150)]
        a_sp, _ = run(v76, f_sp, persist_s=ps)
        print(f"INFO 5 window {ps} s, one spurious frame every {every / FPS:.2f} s for 10 s: "
              f"{len(a_sp)} warning(s)")
frames = [[(*PILLOW, BED, 0.45)] if 30 <= k < 34 else [] for k in range(90)]        # one 4-frame burst
a76b, _ = run(v76, frames)
check(f"5 sparse (1 frame / 0.5 s) and short-burst (4 frames) detections: v7.6 warnings {len(a76s)} and "
      f"{len(a76b)} (want 0 and 0)", not a76s and not a76b, (a76s, a76b))

# 6. Revival is limited to 2 s: a detection 3 s after loss is a NEW track (a different object is not merged)
frames = [[(*PILLOW, BED, 0.6)] for _ in range(15)] + [[] for _ in range(45 + 11)] + \
         [[(*PILLOW, UMBRELLA, 0.6)] for _ in range(15)]
_, f76 = run(v76, frames)
created = f76.tracker.next_id - 1
check(f"6 object back after 3 s: {created} tracks created, revivals {f76.tracker.revived} (want 2 and 0)",
      f76.tracker.revived == 0 and created == 2, (created, f76.tracker.revived))

# 7. The exact failure (walk 2026-11-12 11:27:18, replayed 2026-11-13): an object is warned, then lost while the
#    camera turns about 680 px in 6 frames; a detection appears at the same PIXEL position with another label.
#    v7.6 revived it as the same object and carried "already warned". v7.6b: new identity -> it must be warned.
#    Counterpart: the same gap with a STILL camera continues the same object and must NOT repeat the warning.
SUIT, FRIDGE_ = 28, 72
def turn_case(mod, step_px, fix=True):
    flt = mod.ObstacleFilter(mod.Corridor("0.30,0.70,0.42,0.58,0.45", W, H))
    if not fix:
        flt.tracker.uncertain_px = 1e9                # = v7.6 before the fix
    X = (560, 380, 820, 690)
    alerts = []
    # real order: still until the track is DROPPED (> 10 missed frames), THEN the camera turns while it is in the
    # lost list (lost boxes are not moved with the camera), then a detection lands on its old pixel position
    seq = ([([(*X, SUIT, 0.6)], (0, 0))] * 12 + [([], (0, 0))] * 11 + [([], (step_px, 0))] * 6
           + [([(*X, FRIDGE_, 0.6)], (0, 0))] * 15)
    for k, (dets, sh) in enumerate(seq):
        a = flt.update(dets, T0 + k / FPS, sh)
        if a:
            alerts.append((round(k / FPS, 2), a.id, mod.LABELS[a.cls]))
    return alerts
for mod, name in ((v76, "v7.6b"),):
    t_turn = turn_case(mod, 113.0)
    t_still = turn_case(mod, 0.0)
    t_off = turn_case(mod, 113.0, fix=False)
    check(f"7c the test catches the failure: with the fix OFF the new object is NOT warned ({t_off})",
          len(t_off) == 1, t_off)
    check(f"7a exact failure: warned, lost during a 680 px camera turn, different object at the same pixel spot: "
          f"{name} warnings {t_turn} (want 2: the new object is warned)", len(t_turn) == 2, t_turn)
    check(f"7b same gap with a STILL camera: {name} warnings {t_still} (want 1: same object, no repeat)",
          len(t_still) == 1, t_still)

# 8. v7.6c: the 2026-11-11 20:20:09 'oven' (drawer unit far away at the corridor's far end, weak, intermittent) was
#    confirmed by the v7.6 evidence rule - a warning v7.5 never gave. Same sparse pattern as case 1, but FAR (base
#    y = 380 of 720): v7.6c must not warn; with the near limit off (= v7.6b) it does (the test catches it).
FAR = (450, 150, 830, 380)
far_frames = [[(*FAR, 69, 0.45)] if f else [] for f in [bool(x) for x in frames_case1]]
a_c, _ = run(v76, far_frames)
a_b, _ = run(v76, far_frames, evidence_near_frac=0.0)
a_5, _ = run(v75, far_frames)
check(f"8a far, weak, intermittent object: v7.6c warnings {len(a_c)} (want 0, like v7.5: {len(a_5)})",
      len(a_c) == 0 and len(a_5) == 0, (a_c, a_5))
check(f"8b the test catches the v7.6b defect: with the near limit off it warns {len(a_b)} time(s)", len(a_b) >= 1, a_b)
a_near, _ = run(v76, frames_case1)
check(f"8c the near pillow case is unchanged in v7.6c: warns at {a_near[0][0] if a_near else 'NEVER'} s",
      bool(a_near) and a_near[0][0] <= 6.5, a_near)

print("ALL PASSED" if not fails else f"{fails} FAILED")
