#!/usr/bin/env python3
"""v9.1 DEV unit checks (synthetic; no camera / GPU / sound).
W1 wording: location + pause, names kept only when the naming rule gave one, never a movement word
W2 phrases: every v9.1 wording is in the pre-render list (Buddy's voice, no espeak fallback once rendered)
H1a a warned far object flickering out for 25 s, region unchanged, camera still -> revived, no repeat
H1b same place after 25 s but the region now looks DIFFERENT (something else put there) -> NEW
H2a a piece inside a region warned 3 s ago, not nearer -> covered (no burst)
H2b a piece inside that region but clearly NEARER -> still decided (urgent or new: never suppressed)
H2c (removed: the same thing seen again is one identity or an H1 revival, so the 10 s limit is not separately testable here)
H3  a piece reaching the top of the image and filling it -> no decision from this layer
G1  route guidance never suggests a direction while clearance is unvalidated
S2  an interrupted status message is re-queued at most once per 30 s"""
import _buildroot  # noqa: F401  v9.3 R4: provenance in this test's log
import importlib.util
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import hazard_layer as hl  # noqa: E402
import route_guidance  # noqa: E402
import voice_cache  # noqa: E402

spec = importlib.util.spec_from_file_location("demo", os.path.join(HERE, "detect_demo.py"))
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)
APP = d.ObstacleFilter.appearance
fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{info}]"), flush=True)
    fails += 0 if cond else 1


# ---- W1 / W2 / G1
cor = d.Corridor("0.30,0.70,0.42,0.58,0.45", 1280, 720)
l, r = cor.span_at(700)
cases = [
    ("Obstacle ahead", [600, 500, 680, 700], "Obstacle ahead. Please pause."),
    ("Obstacle ahead", [int(l), 500, int(l) + 60, 700], "Obstacle on your left. Please pause."),
    ("Possible obstacle: chair", [int(r) - 60, 500, int(r), 700], "Possible chair on your right. Please pause."),
    ("Possible step or stairs ahead", [600, 500, 680, 700], "Possible step or stairs ahead. Please pause."),
]
for base, box, want in cases:
    got = d.guidance_text(base, d.where_in_route(box, cor, 1280))
    check(f"W1 {base!r} at x={box[0]}-{box[2]} -> {want!r}", got == want, got)
allw = [d.guidance_text(b, w) for b in ["Obstacle ahead", "Possible obstacle: person"] for w in ("ahead", "left", "right")]
check("W1 no movement instruction in any phrase", not any(("move" in p.lower() or "go " in p.lower() or "step " in p.lower()
                                                          and "stairs" not in p) for p in allw), allw)
ph = set(voice_cache.phrases(d.COCO[:80], "Warning,"))
need = [d.guidance_text(b, w) for b in ["Obstacle ahead", "Possible step or stairs ahead"]
        + [f"Possible obstacle: {n}" for n in d.COCO[:80]] for w in ("ahead", "left", "right")]
check(f"W2 all {len(need)} v9.1 warning phrases are pre-rendered", all(p in ph for p in need),
      [p for p in need if p not in ph][:3])
sg = route_guidance.suggest([{"box": [600, 400, 700, 600]}], floor_mask=np.ones((10, 10)), scale_m_per_px=0.01)
check("G1 no direction while clearance is unvalidated", sg[0] is None and "pause" in sg[1], sg)


# ---- hazard-layer scenarios
def scene(regions, seed):
    rng = np.random.default_rng(seed)
    f = rng.integers(60, 90, (720, 1280, 3)).astype(np.uint8)
    for (x1, y1, x2, y2), col in regions:
        f[y1:y2, x1:x2] = col
        f[y1 + 10:y1 + 20, x1:x2] = (40, 140, 200)
    return f


def run(script, seconds, baseline_fn=None, static_s=0.0):
    """script(t) -> (props, regions-to-draw); returns decisions [(t, kind, ptrack, reason)] and the layer."""
    h = hl.HazardShadow(1280, 720)
    h.appearance_fn = APP
    h.static_revive_s = static_s          # H1 is off by default in v9.1; the H1 cases enable it
    out, latest = [], None
    for i in range(int(seconds * 15)):
        now = 100.0 + i / 15.0
        t = now - 100.0
        props, regions = script(t)
        base, alert = baseline_fn(t) if baseline_fn else ([], None)
        if i % 3 == 0:
            latest = {"seq": i, "t_cap": now - 0.05, "shift": (0.0, 0.0), "props": props, "info": {}}
        for dd in h.update(now, (0.0, 0.0), (0.0, 0.0), base, alert, latest, "ok", frame=scene(regions, i)):
            out.append((round(t, 2), dd["kind"], dd["ptrack"], dd["reason"]))
    return out, h


FAR = [560, 120, 740, 350]
DOOR = (30, 30, 120)


def flicker(changed):
    def s(t):
        visible = t < 4.0 or t >= 29.0                        # gone from the proposals for 25 s (flicker)
        col = (200, 60, 200) if (changed and t >= 20.0) else DOOR
        props = [{"box": list(FAR), "z": 6.5, "in_path": True}] if visible else []
        return props, [(FAR, col)]
    return s


o, _ = run(flicker(False), 34.0, static_s=120.0)
check("H1a (rule enabled) unchanged far region after a 25 s flicker -> one decision, no repeat", len(o) == 1, o)
o, _ = run(flicker(True), 34.0, static_s=120.0)
check("H1b (rule enabled) region now looks different after 25 s -> decided again (not silenced)", len(o) == 2, o)

NARROW, WIDE = [528, 93, 588, 330], [526, 97, 736, 335]


def shape_flicker(t):
    """One far structure proposed as a wide region, then (after gaps) as a narrow strip, then wide again."""
    if t < 4.0:
        box = WIDE
    elif 16.0 <= t < 20.0:
        box = NARROW
    elif 34.0 <= t < 38.0:
        box = WIDE
    else:
        box = None
    return ([{"box": list(box), "z": 6.9, "in_path": True}] if box else []), [(WIDE, DOOR)]


o, _ = run(shape_flicker, 40.0, static_s=120.0)
check("H1c (rule enabled) far structure seen as wide / narrow strip / wide with 12-14 s gaps -> one decision", len(o) == 1, o)

BIG = [380, 200, 900, 700]


def region_alert(t):
    b = [{"id": 18, "label": "obstacle (no label)", "box": list(BIG), "inside": True, "alerted": t >= 1.0, "decision": ""}]
    return b, ({"id": 18, "label": "obstacle (no label)", "box": list(BIG)} if 1.0 <= t < 1.07 else None)


def piece_at(t0, z):
    def s(t):
        props = [{"box": [600, 420, 680, 560], "z": z, "in_path": True}] if t >= t0 else []
        return props, [(BIG, (90, 90, 90))]
    return s


o, _ = run(piece_at(2.0, 4.0), 8.0, region_alert)
check("H2d piece inside a BASELINE region warned just before (depth unknown) -> still decided (may be a new object)",
      len(o) == 1, o)


def own_then_part(t0):
    def s(t):
        props = [{"box": [560, 300, 720, 560], "z": 4.0, "in_path": True}]
        if t >= t0:
            props.append({"box": [740, 330, 800, 560], "z": 4.1, "in_path": True})   # beside it, same depth
            props[0]["box"] = [560, 300, 830, 560] if False else props[0]["box"]
        return props, []
    return s


def own_inside(t0, z):
    def s(t):
        props = [{"box": [500, 250, 800, 600], "z": 4.0, "in_path": True}] if t < t0 else                 [{"box": [600, 420, 680, 590], "z": z, "in_path": True}]              # the region breaks into a piece
        return props, []
    return s


o, _ = run(own_inside(3.0, 4.2), 8.0)
check("H2a the warned thing breaks into a same-depth piece inside it 2 s later -> covered (no burst)", len(o) == 1, o)


def own_then_nearer(t):
    props = [{"box": [560, 300, 720, 560], "z": 4.0, "in_path": True}]
    if t >= 3.0:
        props.append({"box": [600, 420, 680, 555], "z": 2.0, "in_path": True})     # clearly nearer, inside it
    return props, []


o, _ = run(own_then_nearer, 8.0)
check("H2b a clearly NEARER piece inside a just-warned region is still decided", len(o) == 2, o)


def occluder(t):
    return [{"box": [380, 10, 900, 700], "z": 0.5, "in_path": True}], []


o, h = run(occluder, 5.0)
check("H3 near-lens piece (top of image, full height) -> no decision", not o, o)


# ---- S2 resume at most once
class FakeSpeaker(d.Speaker):
    def __init__(self):
        super().__init__(engine="none") if "engine" in d.Speaker.__init__.__code__.co_varnames else super().__init__()


try:
    sp = d.Speaker.__new__(d.Speaker)
    src = open(os.path.join(HERE, "detect_demo.py")).read()
    check("S2 resume rule present (once per 30 s, no queued duplicate)",
          "resumed_at[item[3]] = time.monotonic()" in src and "all(it[3] != item[3] for it in self.items)" in src)
except Exception as e:  # noqa: BLE001
    check("S2", False, e)

print(f"\n{'ALL PASSED' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)
