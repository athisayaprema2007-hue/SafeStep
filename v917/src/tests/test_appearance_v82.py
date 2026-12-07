#!/usr/bin/env python3
"""v9.0 RC appearance revival (synthetic frames + the filter's REAL appearance signature; no camera/GPU/sound).
I14a the same object comes back after a 300 px camera turn, 60 px off the compensated position -> revived, no repeat
I14b a DIFFERENT-looking object at that spot after the turn -> NEW (not silenced)
I14c same look but a much different depth (40 %) -> NEW"""
import _buildroot  # v9.2 F7: provenance + exit status
import importlib.util
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import hazard_layer as hl  # noqa: E402

spec = importlib.util.spec_from_file_location("demo", os.path.join(HERE, "detect_demo.py"))
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)
APP = d.ObstacleFilter.appearance
fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{info}]"), flush=True)
    fails += 0 if cond else 1


def scene(box, colour, noise_seed):
    rng = np.random.default_rng(noise_seed)
    f = (rng.integers(60, 90, (720, 1280, 3))).astype(np.uint8)          # textured grey-brown floor/wall
    f[:, :, 2] = np.clip(f[:, :, 2].astype(int) + 40, 0, 255)
    if box is not None:
        x1, y1, x2, y2 = [int(v) for v in box]
        f[y1:y2, x1:x2] = colour
        f[y1 + 10:y1 + 20, x1:x2] = (40, 140, 200)                         # a coloured band (like the stool's top)
    return f


def run(second_colour, second_z):
    h = hl.HazardShadow(1280, 720)
    h.appearance_fn = APP
    out, latest, prev = [], None, (0.0, 0.0)
    for i in range(int(12 * 15)):
        now = 100.0 + i / 15.0
        t = now - 100.0
        if t < 3.0:
            cam, box, col, z = (0.0, 0.0), [580, 350, 700, 470], (235, 235, 235), 3.4
        elif t < 6.0:
            cam, box, col, z = (300.0, 0.0), None, None, None                  # camera turned away: object out of view
        else:
            cam, box, col, z = (0.0, 0.0), [640, 350, 760, 470], second_colour, second_z   # back, 60 px off
        frame = scene(box, col if col is not None else (0, 0, 0), i)
        props = [{"box": list(box), "z": z, "in_path": True}] if box is not None else []
        if i % 3 == 0:
            latest = {"seq": i, "t_cap": now - 0.05, "shift": cam, "props": props, "info": {}}
        fs = (cam[0] - prev[0], cam[1] - prev[1])
        prev = cam
        for dd in h.update(now, cam, fs, [], None, latest, "ok", frame=frame):
            out.append((round(t, 2), dd["kind"], dd["ptrack"]))
    return out, h


out, h = run((235, 235, 235), 3.45)
check(f"I14a same object back after a 300 px turn: revived, no repeat {out} revived {h.ids['revived']}",
      len(out) == 1 and h.ids["revived"] >= 1)
out, h = run((25, 25, 30), 3.45)
check(f"I14b different-looking object at that spot: NEW {out}", len(out) == 2 and out[1][0] >= 6.0)
out, h = run((235, 235, 235), 2.0)
check(f"I14c same look, 40 % nearer: NEW (not revived) {out}", len(out) == 2 and out[1][0] >= 6.0)
print("ALL PASSED" if not fails else f"{fails} FAILED")
_buildroot.finish(fails)
