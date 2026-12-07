#!/usr/bin/env python3
"""v9.1 A1 announced-area memory (synthetic frames; no camera / GPU / sound). The rule may only cover an UNCHANGED,
NOT-NEARER regrouping of something already announced with the camera still.
A1 far structures regrouped into different boxes (static scene) -> announced once
A2 a NEW object appears inside the announced area at the same depth -> decided
A3 same picture, but the candidate is 15 % nearer -> decided
A4 the camera moves 40 px, then the same regrouping -> decided again (memory erased)
A5 a covered regrouping that then comes clearly nearer -> URGENT
A6 no frame available -> never covered
A7 a new object in a part of the candidate box that was never announced -> decided
A8 overall brightness change only -> still covered (no repeat); a new object under that change -> decided"""
import _buildroot  # noqa: F401  v9.3 R4: provenance in this test's log
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import hazard_layer as hl  # noqa: E402

fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{info}]"), flush=True)
    fails += 0 if cond else 1


G1, G2, G3 = [526, 95, 738, 335], [583, 89, 766, 366], [548, 89, 768, 373]     # groupings seen on 2026-11-15
STRIP = [528, 93, 588, 330]
NEWOBJ = [640, 250, 700, 330]
STILL = (0.0, 0.0)


def scene(extra=None, gain=0, seed=0):
    rng = np.random.default_rng(1)                       # the SAME static scene every frame (+ small sensor noise)
    f = rng.integers(70, 110, (720, 1280, 3)).astype(np.int16)
    f[90:375, 520:600] = (40, 30, 30)                    # door
    f[90:375, 600:700] = (200, 200, 210)                 # dressing table / mirror
    f[90:375, 700:770] = (230, 230, 235)                 # wardrobe
    if extra is not None:
        x1, y1, x2, y2 = extra
        f[y1:y2, x1:x2] = (20, 90, 200)
    f += np.random.default_rng(seed).integers(-4, 5, f.shape).astype(np.int16) + gain
    return np.clip(f, 0, 255).astype(np.uint8)


def run(script, seconds, with_frame=True):
    """script(t) -> (box or None, z, extra object box or None, camera offset, brightness gain)"""
    h = hl.HazardShadow(1280, 720)
    h.area_on = True                    # v9.2: the rule is disabled by default; this file tests the rule itself
    out, latest, prev = [], None, STILL
    for i in range(int(seconds * 15)):
        now = 100.0 + i / 15.0
        box, z, extra, cam, gain = script(now - 100.0)
        if i % 3 == 0:
            latest = {"seq": i, "t_cap": now - 0.05, "shift": cam,
                      "props": [{"box": list(box), "z": z, "in_path": True}] if box else [], "info": {}}
        fs, prev = (cam[0] - prev[0], cam[1] - prev[1]), cam
        for dd in h.update(now, cam, fs, [], None, latest, "ok", frame=scene(extra, gain, i) if with_frame else None):
            out.append((round(now - 100.0, 1), dd["kind"], dd["box"]))
    return out, h


INNER = [540, 100, 720, 330]                                 # lies wholly inside G1
WIDE = [526, 95, 780, 335]                                   # 83 % inside G1: its right strip was never announced
MARGIN_OBJ = [745, 200, 778, 300]


def seq(t, second=INNER, z2=6.9, extra=None, extra_from=None, cam_at=None, gain_from=None, later=()):
    """G1 at 0-3 s, `second` at 16-19 s (13 s gap: beyond the 10 s identity revival), then `later` boxes every 16 s."""
    cam = (40.0, 0.0) if (cam_at is not None and t >= cam_at) else STILL
    ex = extra if (extra_from is not None and t >= extra_from) else None
    gain = 25 if (gain_from is not None and t >= gain_from) else 0
    boxes = [G1, second] + list(later)
    k, r = int(t // 16), t % 16
    if k < len(boxes) and r < 3.0:
        return boxes[k], (6.9 if k == 0 else z2), ex, cam, gain
    return None, 0, ex, cam, gain


o, h = run(lambda t: seq(t, second=G2, later=(STRIP, G3)), 52.0)
check("A1 static far structures: G1 announced, G2 (73 % inside) announced, then STRIP and G3 covered -> 2 in all",
      len(o) == 2 and o[1][2] == G2, o)
o, _ = run(lambda t: seq(t), 20.0)
check("A1b a regrouping wholly inside the announced area, unchanged -> covered", len(o) == 1, o)
o, _ = run(lambda t: seq(t, extra=NEWOBJ, extra_from=6.0), 20.0)
check("A2 new object inside the announced area, same depth -> decided", len(o) == 2, o)
o, _ = run(lambda t: seq(t, z2=6.9 * 0.85), 20.0)
check("A3 unchanged picture but 15 % nearer -> decided", len(o) == 2, o)
o, _ = run(lambda t: seq(t, cam_at=5.0), 20.0)
check("A4 camera moved 40 px -> memory erased, decided again", len(o) == 2, o)


def approach(t):
    if t < 3.0:
        return G1, 6.9, None, STILL, 0
    if t < 16.0:
        return None, 0, None, STILL, 0
    return INNER, (6.9 if t < 21.0 else 4.6), None, STILL, 0


o, _ = run(approach, 27.0)
# v9.13 C6: the expectation was URGENT (via the "nearer at this bearing" rule, another identity). Now a second, ordinary warning.
check("A5 (changed in v9.13) covered regrouping that then comes clearly nearer -> warned again (ordinary, not urgent)",
      len(o) == 2 and o[1][1] == "new", o)
o, _ = run(lambda t: seq(t), 20.0, with_frame=False)
check("A6 no frame -> never covered", len(o) == 2, o)
o, _ = run(lambda t: seq(t, second=WIDE), 20.0)
check("A7a candidate 83 % inside the announced area, unchanged -> covered", len(o) == 1, o)
o, _ = run(lambda t: seq(t, second=WIDE, extra=MARGIN_OBJ, extra_from=6.0), 20.0)
check("A7b new object in the never-announced margin of that candidate -> decided", len(o) == 2, o)
o, _ = run(lambda t: seq(t, gain_from=5.0), 20.0)
check("A8a overall brightness change only -> still covered", len(o) == 1, o)
o, _ = run(lambda t: seq(t, gain_from=5.0, extra=NEWOBJ, extra_from=6.0), 20.0)
check("A8b new object under a brightness change -> decided", len(o) == 2, o)
print("ALL PASSED" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
