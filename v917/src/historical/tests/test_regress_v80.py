#!/usr/bin/env python3
"""v8.0 DEV targeted regression cases, END TO END on synthetic pinhole depth (no camera/GPU/sound):
   synthetic depth -> obstacle_proposals (real) -> the warning filter's REAL in-path rule (Corridor.assess from
   detect_demo) -> hazard_layer (real).
Each case states the DESIRED behaviour. A case that v8.0 does not meet is reported as "KNOWN GAP" (not hidden,
not counted as a pass). Synthetic geometry is exact; real depth is noisier, so a pass here is necessary, not
sufficient."""
import importlib.util
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import hazard_layer as hl  # noqa: E402
import obstacle_proposals as op  # noqa: E402

spec = importlib.util.spec_from_file_location("demo", os.path.join(HERE, "detect_demo.py"))
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)

DW, DH, W, H = 518, 294, 1280, 720
F, CAM_H, V0 = 400.0, 1.0, 60.0
SX = W / DW
COR = d.Corridor("0.30,0.70,0.42,0.58,0.45", W, H)
REGION = op.region_on_grid(COR.poly, W, H, DW, DH)
path_test = lambda b: COR.assess(b, 0.25, 0.08)[0]  # noqa: E731  (same arguments as the live filter)
results = []


def report(name, ok, info):
    tag = "PASS " if ok else "KNOWN GAP "
    print(f"{tag}{name}   [{info}]", flush=True)
    results.append(ok)


def floor():
    v = np.arange(DH, dtype=np.float64)[:, None] * np.ones((1, DW))
    with np.errstate(divide="ignore"):
        z = F * CAM_H / (v - V0)
    z[v <= V0 + 1] = 15.0
    return z.astype(np.float32)


def box(z, c1, c2, dist, height):
    r1 = int(round(V0 + F * (CAM_H - height) / dist))
    r2 = int(round(V0 + F * CAM_H / dist))
    z[r1:r2, c1:c2] = np.minimum(z[r1:r2, c1:c2], dist)


def lab_for(z):
    lab = np.zeros((DH, DW), bool)
    lab[int(V0) + 10:, :] = True
    return lab


def run(objects, seconds=8.0, fps=15.0, depth_every=3):
    """objects: list of (t_on, c1, c2, dist, height). Returns (shadow decisions, proposals of the last map)."""
    P = op.Proposals()
    hz = hl.HazardShadow(W, H, path_test=path_test)
    seq, latest, out, last_props = 0, None, [], []
    for i in range(int(seconds * fps)):
        now = 100.0 + i / fps
        if i % depth_every == 0:
            z = floor()
            for t_on, c1, c2, dist, height in objects:
                if now - 100.0 >= t_on:
                    box(z, c1, c2, dist, height)
            props, info = P.propose(z, lab_for(z), REGION, W, H)
            seq += 1
            latest = {"seq": seq, "t_cap": now - 0.05, "shift": (0.0, 0.0), "props": props, "info": info}
            last_props = props
        for dd in hz.update(now, (0.0, 0.0), (0.0, 0.0), [], None, latest, "ok"):
            out.append((round(now - 100.0, 2), dd["kind"], dd["box"], round(dd["z"], 2)))
    return out, last_props, hz


def fx(c):
    return int(c * SX)


# --- 0 sanity: the bag/stool-like pair still gets two first warnings through the real in-path rule ------------
out, props, hz = run([(0.5, 235, 285, 3.4, 0.25), (0.5, 230, 285, 4.9, 0.45)])
report(f"0 bag-like (3.4) + stool-like (4.9): two NEW warnings, nearer first {[(o[0], o[1], o[3]) for o in out]}",
       len(out) == 2 and out[0][3] < out[1][3], f"rejected by in-path rule {hz.n_path_rejected}")

# --- 1 NARROW real obstructions in the middle of the path -----------------------------------------------------
# a pole / chair leg / walking stick: real hazard, base centre inside the corridor, narrow.
for name, c1, c2, dist, height in [("1a pole 7 grid px (~17 frame px) wide at 2.5, 0.8 tall", 255, 262, 2.5, 0.8),
                                   ("1b post 14 px (~35 frame px) wide at 1.8, 0.5 tall", 250, 264, 1.8, 0.5),
                                   ("1c narrow box 24 px (~59 frame px) wide at 3.0, 0.4 tall", 245, 269, 3.0, 0.4)]:
    out, props, hz = run([(0.5, c1, c2, dist, height)])
    inp = [p for p in props if p["in_path"]]
    cov = None
    if inp:
        b = inp[0]["box"]
        left, right = COR.span_at(b[3])
        cov = round((min(b[2], right) - max(b[0], left)) / (right - left), 2)
    report(f"{name}: DESIRED one NEW warning; got {[(o[0], o[1]) for o in out]}",
           len(out) == 1,
           f"proposed {len(inp)} (box {inp[0]['box'] if inp else None}, corridor coverage {cov}); "
           f"in-path rule rejected {hz.n_path_rejected} (needs >= 25 % of corridor width)")

# --- 2 two DISTINCT obstacles touching in the image at SIMILAR depth --------------------------------------------
# 2a both appear together (3.0 and 3.15, 5 % apart: below the 16 % depth split)
out, props, hz = run([(0.5, 222, 252, 3.0, 0.30), (0.5, 252, 290, 3.15, 0.35)])
inp = [p for p in props if p["in_path"]]
report(f"2a two touching objects appear together: DESIRED at least one warning covering both; got "
       f"{[(o[0], o[1], o[2]) for o in out]}",
       len(out) >= 1 and out[0][2][0] <= fx(224) and out[0][2][2] >= fx(288),
       f"{len(inp)} proposal(s): {[p['box'] for p in inp]} (merged into one = both covered by one warning)")
# 2b staggered: object A (warned) and then object B placed against it at similar depth
out, props, hz = run([(0.5, 200, 252, 3.0, 0.30), (4.0, 252, 292, 3.15, 0.35)])   # A ~40 % of the width
inp = [p for p in props if p["in_path"]]
report(f"2b B placed against an already-warned A at similar depth: DESIRED a NEW warning for B; got "
       f"{[(o[0], o[1], o[2]) for o in out]}",
       len(out) == 2 and out[0][0] < 4.0 and out[1][0] >= 4.0,
       f"last map: {len(inp)} proposal(s) {[p['box'] for p in inp]}; the merged blob continues A's track")
# 2c staggered at clearly different depth (3.0 then 3.8, 27 % apart) - control case for the depth split
out, props, hz = run([(0.5, 200, 252, 3.0, 0.30), (4.0, 252, 292, 3.8, 0.35)])
report(f"2c B against A but 27 % farther: DESIRED a NEW warning for B; got {[(o[0], o[1], o[3]) for o in out]}",
       len(out) == 2 and out[0][0] < 4.0 and out[1][0] >= 4.0, "depth split separates them; B alone must also "
       "pass the in-path rule")
n_gap = results.count(False)
print(f"{len(results) - n_gap} pass, {n_gap} KNOWN GAP(S)")
