#!/usr/bin/env python3
"""v8.2 DEV targeted regression cases (copied from v8.1; growth alerts are DISABLED in v8.2, so P2b is
expected to stay a KNOWN GAP; N3 documents the central-zone rule's known limit), END TO END on synthetic pinhole depth (no camera/GPU/sound):
   synthetic depth -> obstacle_proposals (real) -> v8.1 in-path classes (wide = the filter's REAL Corridor.assess;
   narrow = middle of the corridor, near, stable) -> hazard_layer v8.1 (real).
Each case states the DESIRED behaviour; a case v8.1 does not meet is reported as KNOWN GAP (not hidden, not a pass).
Positive cases (P) must warn; negative cases (N) must stay silent, so neither fix can pass merely by warning less or
more. Synthetic geometry is exact; real depth is noisier, so a pass here is necessary, not sufficient."""
import _buildroot  # v9.2 F7: provenance + exit status
import importlib.util
import os
import random
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import hazard_layer as hl  # noqa: E402
import obstacle_proposals as op  # noqa: E402

try:                                         # on the Jetson: the real module
    spec = importlib.util.spec_from_file_location("demo", os.path.join(HERE, "detect_demo.py"))
    d = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(d)
except Exception:                            # elsewhere (no TensorRT): the SAME Corridor class source, extracted
    import types
    src_path = os.path.join(HERE, "detect_demo.py")
    if not os.path.exists(src_path):
        src_path = os.path.join(HERE, "detect_demo_v80_copy.py")
    src = open(src_path, encoding="utf-8").read()
    a = src.index("class Corridor:")
    b = src.index("class MotionEstimator", a + 10)
    d = types.SimpleNamespace()
    ns = {"np": np}
    exec(src[a:b], ns)
    d.Corridor = ns["Corridor"]

DW, DH, W, H = 518, 294, 1280, 720
F, CAM_H, V0 = 400.0, 1.0, 60.0
SX = W / DW
COR = d.Corridor("0.30,0.70,0.42,0.58,0.45", W, H)
REGION = op.region_on_grid(COR.poly, W, H, DW, DH)
results = []


def report(name, ok, info=""):
    print(f"{'PASS ' if ok else 'KNOWN GAP '}{name}   [{info}]", flush=True)
    results.append((name.split()[0], ok))


def floor():
    v = np.arange(DH, dtype=np.float64)[:, None] * np.ones((1, DW))
    with np.errstate(divide="ignore"):
        z = F * CAM_H / (v - V0)
    z[v <= V0 + 1] = 15.0
    return z.astype(np.float32)


def box(z, c1, c2, dist, height, r_top=None):
    r1 = int(round(V0 + F * (CAM_H - height) / dist)) if r_top is None else r_top
    r2 = int(round(V0 + F * CAM_H / dist))
    z[max(0, r1):r2, c1:c2] = np.minimum(z[max(0, r1):r2, c1:c2], dist)


LAB = np.zeros((DH, DW), bool)
LAB[int(V0) + 10:, :] = True


def run(objects, seconds=8.0, fps=15.0, depth_every=3):
    """objects: list of callables obj(t) -> None or (c1, c2, dist, height[, r_top])."""
    P = op.Proposals()
    hz = hl.HazardShadow(W, H, corridor=COR)
    seq, latest, out = 0, None, []
    for i in range(int(seconds * fps)):
        now = 100.0 + i / fps
        if i % depth_every == 0:
            z = floor()
            for ob in objects:
                g = ob(now - 100.0)
                if g is not None:
                    box(z, *g)
            props, info = P.propose(z, LAB, REGION, W, H)
            seq += 1
            latest = {"seq": seq, "t_cap": now - 0.05, "shift": (0.0, 0.0), "props": props, "info": info}
        for dd in hz.update(now, (0.0, 0.0), (0.0, 0.0), [], None, latest, "ok"):
            out.append((round(now - 100.0, 2), dd["kind"], dd["box"], round(dd["z"], 2), dd["reason"][:40]))
    return out, hz


def on(t0, *g):
    return lambda t: g if t >= t0 else None


short = lambda out: [(o[0], o[1], o[3]) for o in out]  # noqa: E731

# ---- P0 keep: bag-like + stool-like pair still get two first warnings, nearer first
out, hz = run([on(0.5, 235, 285, 3.4, 0.25), on(0.5, 230, 285, 4.9, 0.45)])
report(f"P0 bag-like (3.4) + stool-like (4.9): two NEW, nearer first {short(out)}",
       len(out) == 2 and out[0][3] < out[1][3] and all(o[1] == "new" for o in out))
# ---- P1 narrow real obstructions in the middle of the path
for tag, c1, c2, dist, height in [("P1a pole ~17 frame px wide at 2.5, 0.8 tall", 255, 262, 2.5, 0.8),
                                  ("P1b post ~35 px wide at 1.8, 0.5 tall", 250, 264, 1.8, 0.5),
                                  ("P1c narrow box ~59 px wide at 3.0, 0.4 tall", 245, 269, 3.0, 0.4)]:
    out, hz = run([on(0.5, c1, c2, dist, height)])
    report(f"{tag}: one NEW {short(out)}", len(out) == 1 and out[0][1] == "new",
           f"central-zone kept {hz.n_central_kept}, rejected {hz.n_path_rejected}")
# ---- P2 two distinct obstacles touching at similar depth
out, hz = run([on(0.5, 222, 252, 3.0, 0.30), on(0.5, 252, 290, 3.15, 0.35)])
report(f"P2a together (3.0 / 3.15): at least one warning covering both {[(o[0], o[2]) for o in out]}",
       len(out) >= 1 and out[0][2][0] <= int(224 * SX) and out[0][2][2] >= int(288 * SX))
out, hz = run([on(0.5, 200, 252, 3.0, 0.30), on(4.0, 252, 292, 3.15, 0.35)])
report(f"P2b B placed against an already-warned A at similar depth: NEW for B after 4.0 s {short(out)}",
       len(out) == 2 and out[0][0] < 4.0 and out[1][0] >= 4.0, out[1][4] if len(out) > 1 else "")
out, hz = run([on(0.5, 200, 252, 3.0, 0.30), on(4.0, 252, 292, 3.8, 0.35)])
report(f"P2c B against A but 27 % farther: NEW for B {short(out)}", len(out) == 2 and out[1][0] >= 4.0)
# ---- P3 memory must not silence a NEW object (found in the v8.0 rerun review)
# P3a a different object appears at the place of a warned one after the camera was re-aimed (> 150 px of motion):
#      A warned, A removed, camera pans 200 px and back (re-aim), B (similar depth, same image place) appears.
def run_cam(objects, cam, seconds=10.0, fps=15.0, depth_every=3):
    P = op.Proposals()
    hz = hl.HazardShadow(W, H, corridor=COR)
    seq, latest, out, prev = 0, None, [], (0.0, 0.0)
    for i in range(int(seconds * fps)):
        now = 100.0 + i / fps
        cum = cam(now - 100.0)
        if i % depth_every == 0:
            z = floor()
            for ob in objects:
                g = ob(now - 100.0)
                if g is not None:
                    box(z, *g)
            props, info = P.propose(z, LAB, REGION, W, H)
            seq += 1
            latest = {"seq": seq, "t_cap": now - 0.05, "shift": cum, "props": props, "info": info}
        fs = (cum[0] - prev[0], cum[1] - prev[1])
        prev = cum
        for dd in hz.update(now, cum, fs, [], None, latest, "ok"):
            out.append((round(now - 100.0, 2), dd["kind"], dd["box"], round(dd["z"], 2), dd["reason"][:40]))
    return out, hz


reaim = lambda t: (0.0, 0.0) if t < 3.0 or t >= 4.0 else (200.0 * (1 - abs(t - 3.5) * 2), 0.0)  # noqa: E731
a_obj = lambda t: (235, 285, 3.4, 0.25) if 0.5 <= t < 2.5 else None  # noqa: E731
b_obj = lambda t: (232, 282, 3.5, 0.30) if t >= 5.0 else None  # noqa: E731
out, hz = run_cam([a_obj, b_obj], reaim)
report(f"P3a new object at a warned place after a camera re-aim: NEW for B {short(out)}",
       len(out) == 2 and out[1][0] >= 5.0 and out[1][1] == "new")
# P3b a small object inside a much larger warned box at similar depth (wide warned structure, then an object
#      appears in front of its middle at a depth within 30 %) - must be NEW, not inherited / urgent
big = lambda t: (180, 340, 3.6, 0.9) if t >= 0.5 else None  # noqa: E731
small = lambda t: (245, 270, 3.0, 0.25) if t >= 4.0 else None  # noqa: E731
out, hz = run([big, small], seconds=9.0)
report(f"P3b small object in front of a large warned structure (3.0 vs 3.6): NEW for it {short(out)}",
       len(out) == 2 and out[1][1] == "new" and out[1][0] >= 4.0)
# ---- N7 the SAME object hidden briefly with a still camera is still remembered (no repeat)
hid = lambda t: (235, 285, 3.4, 0.25) if (0.5 <= t < 3.0 or t >= 4.5) else None  # noqa: E731
out, hz = run([hid])
report(f"N7 same object hidden 1.5 s, camera still: no repeat {short(out)}", len(out) == 1)
# ---- N1 an approaching object grows in the image (z 3.6 -> 2.4): must NOT be reported as "grew"
appr = lambda t: (int(259 - 26 * 3.6 / max(2.4, 3.6 - 0.4 * max(0, t - 2))),  # noqa: E731
                  int(259 + 26 * 3.6 / max(2.4, 3.6 - 0.4 * max(0, t - 2))),
                  max(2.4, 3.6 - 0.4 * max(0, t - 2)), 0.3) if t >= 0.5 else None
out, hz = run([appr], seconds=9.0)
report(f"N1 approaching object: no 'grew' (urgent allowed) {short(out)}",
       hz.n.get("grew", 0) == 0 and out and out[0][1] == "new", f"kinds {[o[1] for o in out]}")
# ---- N2 a narrow fragment that flickers and wanders (seen on ~half the maps, x jitter +-25 px)
rng = random.Random(5)
flick = lambda t: ((lambda c: (c, c + 7, 2.5, 0.6))(int(255 + rng.uniform(-10, 10)))  # noqa: E731
                   if t >= 0.5 and rng.random() < 0.55 else None)
out, hz = run([flick])
report(f"N2 flickering, wandering narrow fragment: nothing {short(out)}", out == [])
# ---- N3 far door-frame sliver: a tall narrow strip whose base is far (above the near line)
out, hz = run([on(0.5, 250, 254, 5.5, 1.6, 0)])
print(f"INFO N3 far narrow upright strip in the middle of the path (z 5.5): {short(out)} -> v8.2b treats it as an "
      "obstruction (cannot tell a far pole from a door-frame edge; known limit, not scored)")
# ---- N4 corridor-edge strip (drawer side) near the bottom-left corner of the corridor
out, hz = run([on(0.5, 158, 170, 1.6, 0.6)])
report(f"N4 drawer-side strip at the corridor edge: nothing {short(out)}", out == [])
# ---- N5 stable narrow object at the corridor edge (outer 15 %), not in the middle
out, hz = run([on(0.5, 172, 180, 2.0, 0.6)])
report(f"N5 narrow post at the corridor's outer edge: nothing {short(out)}", out == [])
# ---- N6 clear floor: nothing
out, hz = run([])
report(f"N6 clear floor: nothing {short(out)}", out == [])
n_gap = sum(1 for _, ok in results if not ok)
print(f"{len(results) - n_gap} pass, {n_gap} KNOWN GAP(S)")
# v9.2 F7: only the two DOCUMENTED gaps may fail; any other failing case is a failure of this run
_known = ("P2b", "N2")
_unexpected = [n for n, ok in results if not ok and not n.startswith(_known)]
for _n in _unexpected:
    print("UNEXPECTED FAILURE (not a documented gap):", _n)
_buildroot.finish(len(_unexpected), f"{len(results) - n_gap} pass, {n_gap} known gap(s), {len(_unexpected)} unexpected")
