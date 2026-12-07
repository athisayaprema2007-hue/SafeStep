#!/usr/bin/env python3
"""Cases for the floor-plane change of v9.12. SYNTHETIC depth maps only (a flat floor, one low upright object, and maps
on which part of the floor is bent the way a poor fit was seen live). No camera, GPU inference, player or sound.
These cases show the MECHANISM. They do not show that the live dropout is cured: no footage exists of the camera
position in which it happened.
Run against any build:  SAFESTEP_BUILD=<build folder> python3 test_v912.py     (v9.11 FAILS F1, F3)"""
import inspect

import numpy as np

import _buildroot as B

B.use()
import obstacle_proposals as op  # noqa: E402

fails = 0
DH, DW, W, H = 294, 518, 1280, 720
VH = -0.15 * DH                                    # horizon row above the picture, as in the live rounds
BCO = (1.0 / 1.5) / (DH - 1 - VH)                  # floor: 1/z = BCO * (row - VH); z = 1.5 at the bottom row
FOOT, TOP, C0, C1 = 150, 118, 230, 290             # the object: rows TOP..FOOT, columns C0..C1, upright


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{str(info)[:460]}]"), flush=True)
    fails += 0 if cond else 1


def attempt(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        check(name, False, f"{type(e).__name__}: {e}")


def scene(bent):
    """-> (depth, floor mask). bent: the FAR part of the floor reads 8 % too near (a depth-model bend). The fitted
    plane then gets shallower and its horizon moves up, as on the poor fits of the live rounds."""
    rows = np.arange(DH, dtype=np.float64)[:, None] * np.ones((1, DW))
    depth = 1.0 / (BCO * (rows - VH))
    floor = np.zeros((DH, DW), bool)
    floor[int(0.45 * DH):] = True
    if bent:
        depth[int(0.45 * DH):215] *= 0.92
    depth[TOP:FOOT + 1, C0:C1] = 1.0 / (BCO * (FOOT - VH))        # upright surface at the depth of its foot row
    floor[TOP:FOOT + 1, C0:C1] = False
    return depth.astype(np.float32), floor


def has_object(props):
    for p in props:
        b = p["box"]
        cx = 0.5 * (b[0] + b[2]) * DW / W
        if C0 - 10 <= cx <= C1 + 10:
            return True
    return False


def run(pattern, shifts=None, with_shift=True):
    """pattern: 'g' good map, 'b' bent map. -> (per map: object proposed?, infos)."""
    P = op.Proposals()
    region = np.ones((DH, DW), bool)
    takes_shift = "shift" in inspect.signature(P.propose).parameters
    seen, infos = [], []
    for i, ch in enumerate(pattern):
        dep, fm = scene(ch == "b")
        sh = (shifts[i] if shifts else (0.0, 0.0))
        if with_shift and takes_shift:
            props, info = P.propose(dep, fm, region, W, H, sh)
        else:
            props, info = P.propose(dep, fm, region, W, H)
        seen.append(has_object(props))
        infos.append(info)
    return seen, infos


def cases():
    seen_g, info_g = run("gggg")
    seen_b, info_b = run("bbbb")
    check("F0 the synthetic scene behaves like the live one: with a good floor fit the low object is proposed, with a "
          "bent floor (every map) it is not, and the bent fit has the larger residual",
          all(seen_g) and not any(seen_b) and info_b[0].get("res_med", 0) > info_g[0].get("res_med", 1),
          (seen_g, seen_b, info_g[0].get("res_med"), info_b[0].get("res_med"), info_g[0].get("horizon_row_frac"),
           info_b[0].get("horizon_row_frac")))
    seen, infos = run("gbgbbgbbbg")
    check("F1 good and bent maps alternate, camera still: the object is proposed on EVERY map once a good fit was seen",
          all(seen), (seen, [i.get("floor_from") for i in infos]))
    seen, infos = run("gggggg")
    seen0, infos0 = run("gggggg", with_shift=False)
    check("F2 control: steady good fits -> the current fit is used every time (nothing taken from the history), the "
          "same proposals as without the history", seen == seen0 and not any(i.get("floor_from") for i in infos), infos[-1])
    seen, infos = run("gbb", shifts=[(0, 0), (40, 0), (40, 0)])
    check("F3 control: the camera moved 40 px after the good fit -> that fit is NOT reused (the object is missing on "
          "the bent maps, as it would be without the history)", seen == [True, False, False]
          and not any(i.get("floor_from") for i in infos), (seen, [i.get("floor_from") for i in infos]))
    seen, infos = run("gbgb", with_shift=False)
    check("F4 control: a caller that gives no camera position gets the current fit every time, exactly as before",
          seen == [True, False, True, False], seen)
    seen, infos = run("bbbb")
    check("F5 control: never a good fit -> nothing is invented: the object stays missing", not any(seen), seen)


attempt("F cases could not run on this build", cases)
B.finish(fails)
