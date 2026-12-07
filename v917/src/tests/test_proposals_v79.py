#!/usr/bin/env python3
"""v7.9 DEV obstacle_proposals tests: synthetic pinhole scenes (exact geometry), no camera/GPU. Rules only."""
import _buildroot  # v9.2 F7: provenance + exit status
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import obstacle_proposals as op  # noqa: E402

DW, DH, W, H = 518, 294, 1280, 720
F, CAM_H, V0, U0 = 400.0, 1.0, 60.0, 259.0          # focal (grid px), camera height (m), horizon row, centre col
fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{info}]"), flush=True)
    fails += 0 if cond else 1


def floor_depth():
    v = np.arange(DH, dtype=np.float64)[:, None] * np.ones((1, DW))
    with np.errstate(divide="ignore"):
        z = F * CAM_H / (v - V0)                     # planar depth of a level floor
    z[v <= V0 + 1] = 15.0                            # far wall above/near the horizon
    return z.astype(np.float32)


def add_box(z, u1, u2, dist, height):
    """Upright box face at depth `dist`, `height` m tall, standing on the floor (columns u1..u2)."""
    v_foot = V0 + F * CAM_H / dist
    v_top = V0 + F * (CAM_H - height) / dist
    r1, r2 = int(round(v_top)), int(round(v_foot))
    z[r1:r2, u1:u2] = np.minimum(z[r1:r2, u1:u2], dist)
    return r1, r2


floor_lab = np.zeros((DH, DW), bool)
floor_lab[int(V0) + 10:, :] = True
region = np.zeros((DH, DW), bool)
for r in range(int(V0) + 40, DH):                   # corridor: a trapezoid in the lower part
    half = 40 + (r - V0) * 0.5
    region[r, int(U0 - half):int(U0 + half)] = True
P = op.Proposals()

# 1 flat floor only: fit exact, no proposals
z = floor_depth()
props, info = P.propose(z, floor_lab, region, W, H)
check(f"1 flat floor: no proposals (residual {info.get('res_med')})", props == [] and info.get("res_med", 1) < 0.01, info)

# 2 a 25 cm box at 2 m in the corridor -> one upright in-path proposal at ~2 m, height ~0.25
z = floor_depth()
fl = floor_lab.copy()
r1, r2 = add_box(z, 230, 290, 2.0, 0.25)
fl[r1:r2, 230:290] = True                           # the floor model calls the box "floor" (as with the black bag)
props, info = P.propose(z, fl, region, W, H)
inp = [p for p in props if p["in_path"]]
check(f"2 box 25 cm at 2 m (floor model fooled): one in-path proposal {[(p['z'], p['h_max'], p['slope']) for p in inp]}",
      len(inp) == 1 and abs(inp[0]["z"] - 2.0) < 0.05 and 0.18 <= inp[0]["h_max"] <= 0.27 and inp[0]["upright"], props)

# 3 depth scale error (x1.5 everywhere) changes nothing: heights are relative to the fitted floor
props15, _ = P.propose(z * 1.5, fl, region, W, H)
inp15 = [p for p in props15 if p["in_path"]]
check("3 global depth scale x1.5: same proposal, same height fraction",
      len(inp15) == 1 and abs(inp15[0]["h_max"] - inp[0]["h_max"]) < 0.02, props15)

# 4 near floor pixels are not obstacles: a floor 0.6-1 m away has small depth but h ~ 0
check("4 near floor (bottom rows, depth < 1 m) never proposed",
      all(p["box"][3] < H * 0.98 or p["z"] > 1.0 for p in props))

# 5 a floor patch bent upwards by the depth model (depth x0.85 over a floor area) -> floor-like, not in path
z = floor_depth()
z[200:260, 200:320] *= 0.85
props, _ = P.propose(z, floor_lab, region, W, H)
bent = [p for p in props if 200 * H / DH <= p["box"][3] <= 262 * H / DH + 5]
check(f"5 bent floor patch: rejected as floor-like {[(p['slope'], p['in_path']) for p in bent]}",
      not any(p["in_path"] for p in props), props)

# 6 two objects touching in the image at different depths (bag in front of a stool) -> two proposals, right order
z = floor_depth()
fl = floor_lab.copy()
add_box(z, 225, 295, 4.8, 0.45)                     # stool, far
add_box(z, 235, 285, 3.2, 0.25)                     # bag, near (overlaps the stool's lower part in the image)
props, _ = P.propose(z, fl, region, W, H)
inp = sorted([p for p in props if p["in_path"]], key=lambda p: p["z"])
check(f"6 bag in front of stool: two proposals near->far {[p['z'] for p in inp]}",
      len(inp) == 2 and abs(inp[0]["z"] - 3.2) < 0.1 and abs(inp[1]["z"] - 4.8) < 0.15, props)

# 7 the corridor here reaches row V0+40 (= 10 m). A wall at 14 m stands beyond it: not 'in path'; a box in front
#   of it is. (A wall INSIDE the corridor's reach, e.g. a closed door 7 m ahead, IS in path, see 7b.)
z = floor_depth()
v_wall = int(V0 + F * CAM_H / 14.0)
z[:v_wall, :] = np.minimum(z[:v_wall, :], 14.0)
add_box(z, 240, 280, 2.5, 0.3)
props, _ = P.propose(z, floor_lab, region, W, H)
inp = [p for p in props if p["in_path"]]
check(f"7 wall beyond the corridor behind a box: only the box is in path {[p['z'] for p in inp]}",
      len(inp) == 1 and abs(inp[0]["z"] - 2.5) < 0.1, props)
z = floor_depth()
v_wall = int(V0 + F * CAM_H / 7.0)
z[:v_wall, :] = np.minimum(z[:v_wall, :], 7.0)
props, _ = P.propose(z, floor_lab, region, W, H)
check(f"7b closed door/wall inside the corridor's reach (7 m): proposed {[p['z'] for p in props if p['in_path']]}",
      any(p["in_path"] and abs(p["z"] - 7.0) < 0.1 for p in props), props)

# 8 no floor visible -> no proposals, reason logged
props, info = P.propose(floor_depth(), np.zeros((DH, DW), bool), region, W, H)
check(f"8 no floor visible: no proposals ({info.get('why')})", props == [] and "floor" in info.get("why", ""))

# 9 tiny object far away (2 x 2 cm) -> below the size rule
z = floor_depth()
add_box(z, 258, 260, 4.0, 0.04)
props, _ = P.propose(z, floor_lab, region, W, H)
check("9 tiny far object: not proposed", not any(p["in_path"] for p in props), props)

# 10 NaN depth (invalid pixels) does not raise
z = floor_depth()
add_box(z, 230, 290, 2.0, 0.3)
z[100:120, :] = np.nan
try:
    props, _ = P.propose(z, floor_lab, region, W, H)
    check("10 NaN depth rows: no exception, box still proposed", any(p["in_path"] for p in props), props)
except Exception as e:      # noqa: BLE001
    check("10 NaN depth rows: no exception", False, repr(e))
print("ALL PASSED" if not fails else f"{fails} FAILED")
_buildroot.finish(fails)
