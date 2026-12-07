#!/usr/bin/env python3
"""Offline scenarios for repeated warnings with a moving (worn) camera.
Each scenario simulates 15 fps frames. A static object's image box moves by the camera shift
(dx, dy), which the demo measures with MotionEstimator and passes to ObstacleFilter.update().
Reports alerts, repeat classification and warning delay."""
import os  # noqa: F811
import _buildroot  # v9.2 F7: the build under test
import sys
sys.path.insert(0, _buildroot.ROOT)
import detect_demo as d

W, H = 1280, 720
FPS = 15.0
cor = d.Corridor("0.30,0.70,0.42,0.58,0.45", W, H)
CHAIR, PERSON, BACKPACK, FRIDGE, TV = 56, 0, 24, 72, 62
fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + (f"   [{info}]" if info else ""))
    fails += 0 if cond else 1


def sim(frames, compensate=True):
    """frames: list of (dets, (dx, dy)). Returns list of (frame index, time, track, kind, detail)."""
    flt = d.ObstacleFilter(cor)
    out = []
    for i, (dets, shift) in enumerate(frames):
        now = 1000.0 + i / FPS
        a = flt.update(dets, now, shift if compensate else (0.0, 0.0))
        if a:
            out.append((i, now, a.id, *flt.last_repeat))
    return out


def mv(box, x, y=0):
    return (int(box[0] + x), int(box[1] + y), int(box[2] + x), int(box[3] + y))


OBJ = (540, 400, 740, 700)          # obstacle straight ahead


# 1. Same obstacle ahead; wearer turns right (picture moves left 30 px/frame) for 1.2 s, holds 2 s,
#    turns back. Object leaves the corridor (and partly the view) only because of the turn.
def pan_away_and_back(cls=CHAIR, conf=0.8, drop_frames=()):
    frames, x = [], 0.0
    plan = [0.0] * 20 + [-30.0] * 18 + [0.0] * 30 + [30.0] * 18 + [0.0] * 40
    for i, dx in enumerate(plan):
        x += dx
        box = mv(OBJ, x)
        visible = box[2] > 0 and box[0] < W and i not in drop_frames
        dets = [(max(0, box[0]), box[1], min(W - 1, box[2]), box[3], cls, conf)] if visible else []
        frames.append((dets, (dx, 0.0)))
    return frames


r = sim(pan_away_and_back())
check("1 same obstacle, camera turns away 2 s and back: announced once", len(r) == 1, r)
r_old = sim(pan_away_and_back(), compensate=False)
print(f"INFO  ... same scene without motion compensation: {len(r_old)} alert(s) "
      f"(the per-track 10 s re-alert cooldown hides this short turn)")
# 1b. Longer turn (12 s away) - beyond the 10 s per-track cooldown.
def long_turn():
    frames, x = [], 0.0
    plan = [0.0] * 20 + [-30.0] * 18 + [0.0] * 180 + [30.0] * 18 + [0.0] * 40
    for dx in plan:
        x += dx
        box = mv(OBJ, x)
        dets = [(max(0, box[0]), box[1], min(W - 1, box[2]), box[3], CHAIR, 0.8)] if box[2] > 0 and box[0] < W else []
        frames.append((dets, (dx, 0.0)))
    return frames
r = sim(long_turn())
check("1b camera turned away 12 s then back to the same obstacle: announced once", len(r) == 1, r)
r_old = sim(long_turn(), compensate=False)
check("  ... without compensation it repeats (baseline)", len(r_old) >= 2,
      "; ".join(f"{k}: {det}" for *_, k, det in r_old[1:]))

# 2. Same, but detections drop out for 25 frames during the turn (lost track).
r = sim(pan_away_and_back(drop_frames=range(30, 55)))
check("2 lost track during the turn: announced once", len(r) == 1, r)

# 3. Label changes while turning (door: refrigerator <-> tv).
frames = pan_away_and_back(cls=FRIDGE, conf=0.5)
for i, (dets, sh) in enumerate(frames):
    if dets and i % 3 == 0:
        frames[i] = ([(*dets[0][:4], TV, 0.45)], sh)
r = sim(frames)
check("3 label flicker during the turn: announced once", len(r) == 1, r)

# 4. Walking toward the obstacle: box grows ~1.5 %/frame, small camera bob.
frames = []
for i in range(120):
    s = 1 + 0.015 * i
    cx, base = 640, 600 + i
    w, h = 200 * s, 250 * s
    bob = 6.0 if (i // 4) % 2 else -6.0
    frames.append(([(int(cx - w / 2), int(base - h), int(cx + w / 2), min(H - 1, int(base)), BACKPACK, 0.6)],
                   (0.0, bob)))
r = sim(frames)
check("4 walking closer (box grows, camera bobs): announced once", len(r) == 1, r)

# 5. A DIFFERENT obstacle enters right after the first alert, while the first is still ahead.
frames = []
for i in range(80):
    dets = [(*OBJ, CHAIR, 0.8)]
    if i >= 10:     # person walks in from the right edge
        x = max(700, 1280 - 40 * (i - 10))
        dets.append((x, 150, min(W - 1, x + 260), 710, PERSON, 0.9))
    frames.append((dets, (0.0, 0.0)))
r = sim(frames)
first = r[0] if r else None
second = r[1] if len(r) > 1 else None
check("5 new obstacle while the first is still ahead: second alert", second is not None and second[3] == "new", r)
if second:
    # person's box first meets the corridor when x <= ~890 -> frame ~20
    enter = next(i for i in range(10, 80) if max(700, 1280 - 40 * (i - 10)) <= 890)
    delay = (second[0] - enter) / FPS
    check(f"  ... warning delay {delay:.2f} s after entering the corridor (<= 2.5 s)", delay <= 2.5)

# 6. Actual departure and return: object moves out (no camera motion) for 3 s, comes back.
frames = []
for i in range(150):
    if 30 <= i < 30 + 45:
        box = mv(OBJ, 600)        # moved well to the side, out of the corridor
    else:
        box = OBJ
    frames.append(([(*box[:2], min(W - 1, box[2]), box[3], PERSON, 0.9)], (0.0, 0.0)))
r = sim(frames)
check("6 departure and return: announced again", len(r) == 2, r)
check("  ... second classified 'return'", len(r) == 2 and r[1][3] == "return", r[1:] if r else r)

# 7. Floor region changing outline while walking (class 80): announced once.
frames = []
for i in range(100):
    jitter = (i * 37) % 60 - 30
    x1, x2 = 500 + jitter, 780 - jitter // 2
    frames.append(([(x1, 430 + i, x2, min(H - 1, 560 + i), 80, 0.8)], (float(jitter % 7 - 3), 0.0)))
r = sim(frames)
check("7 floor region changing shape while walking: announced once", len(r) == 1, r)

# 8. Previous object lost (not seen leaving); a different-looking object at the same spot soon after.
frames = []
for i in range(120):
    dets = [(*OBJ, CHAIR, 0.8)] if i < 30 else []
    if i >= 45:
        dets = [(560, 120, 720, 710, PERSON, 0.9)]
    frames.append((dets, (0.0, 0.0)))
r = sim(frames)
check("8 different object (person) where a lost chair was: still warned", len(r) == 2, r)
check("  ... logged as new, not as a repeat", len(r) == 2 and r[1][3] == "new", r[1:])

# 9. (live bug 20:20:06) A LARGE merged floor region was warned; the camera moves; later a DIFFERENT,
#    smaller obstacle appears inside where that region is predicted to be -> must still be warned.
frames = []
BIG = (380, 320, 900, 700)          # merged region: backpack + stool + floor between
for i in range(60):
    frames.append(([(*BIG, 80, 0.8)], (0.0, 0.0)))
for i in range(30):                  # camera turns away and back (region out of view)
    frames.append(([], (40.0 if i < 15 else -40.0, 0.0)))
for i in range(60):                  # a pillow (floor region) appears inside the old region's place
    frames.append(([(430, 470, 560, 620, 80, 0.8)], (0.0, 0.0)))
r = sim(frames)
check("9 small NEW floor obstacle inside a previously warned big region: warned", len(r) == 2, r)
frames = [(f[0] if not f[0] or f[0][0][0] != 430 else [(450, 380, 640, 560, BACKPACK, 0.6)], f[1]) for f in frames]
r = sim(frames)
check("  ... same for a detector object (backpack) inside the old floor region: warned", len(r) == 2, r)

# 10. (dev rec 1, 20:06:15) After a long turn, a DIFFERENT floor obstacle with similar colours appears
#     somewhere else in the corridor -> must be warned, not "re-identified" as the old one.
import numpy as np
img = np.zeros((720, 1280, 3), np.uint8); img[:] = (40, 70, 110)          # wooden-floor colour everywhere
flt = d.ObstacleFilter(cor)
alerts = []
STOOL = (520, 320, 800, 470)
for i in range(60):
    a = flt.update([(*STOOL, 80, 0.8)], 2000 + i / FPS, (0.0, 0.0), img)
    alerts += [a.id] if a else []
for i in range(60):                    # long turn: stool out of view, lots of camera motion
    flt.update([], 2004 + i / FPS, (45.0 if i < 30 else -45.0, 0.0), img)
for i in range(60):                    # pillow appears low in the corridor, similar colours
    a = flt.update([(560, 500, 700, 640, 80, 0.8)], 2008 + i / FPS, (0.0, 0.0), img)
    alerts += [a.id] if a else []
check("10 different similar-coloured obstacle after a long turn: warned (not re-identified)", len(alerts) == 2, alerts)

# 11. Second hazard right after a first: waits at most the 1 s gap (one phrase), not 2 s.
frames = []
for i in range(60):
    dets = [(*OBJ, CHAIR, 0.8)]
    if i >= 6:
        dets.append((900, 150, 1200, 710, PERSON, 0.9))
        dets[-1] = (720, 150, 1000, 710, PERSON, 0.9) if i >= 7 else dets[-1]
    frames.append((dets, (0.0, 0.0)))
r = sim(frames)
if len(r) >= 2:
    check(f"11 second hazard warned {(r[1][1] - r[0][1]):.2f} s after the first (gap 1.0 s)", r[1][1] - r[0][1] <= 1.1, r)
else:
    check("11 second hazard warned", False, r)

print(f"\n{'ALL PASSED' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)

