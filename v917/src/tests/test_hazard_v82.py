#!/usr/bin/env python3
"""v8.0 DEV hazard_layer tests: synthetic proposal/baseline sequences (no camera, GPU or sound). Rules only."""
import _buildroot  # v9.2 F7: provenance + exit status
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import hazard_layer as hl  # noqa: E402

fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{info}]"), flush=True)
    fails += 0 if cond else 1


BAG = [580, 350, 700, 470]
STOOL = [565, 225, 700, 350]
BIG = [360, 320, 870, 719]


def prop(box, z):
    return {"box": list(box), "z": z, "in_path": True}


def run(steps, fps=15.0, depth_every=3, **kw):
    """steps(t) -> (props, baseline, alert, depth_status, cum). A depth map every `depth_every` frames."""
    h = hl.HazardShadow(1280, 720, **kw)
    out, seq, latest = [], 0, None
    prev = (0.0, 0.0)
    for i in range(int(12 * fps)):
        now = 100.0 + i / fps
        props, base, alert, dstat, cum = steps(now - 100.0)
        if i % depth_every == 0 and props is not None:
            seq += 1
            latest = {"seq": seq, "t_cap": now - 0.05, "shift": cum, "props": props, "info": {}}
        fs = (cum[0] - prev[0], cum[1] - prev[1])
        prev = cum
        for d in h.update(now, cum, fs, base, alert(now - 100.0) if callable(alert) else alert, latest, dstat):
            out.append((round(now - 100.0, 2), d["kind"], d["ptrack"], d["reason"]))
    return out, h


still = (0.0, 0.0)
# 1 an unnamed object (no baseline track) -> one NEW warning after persistence (3 of 4 depth maps), not before
out, h = run(lambda t: ([prop(BAG, 3.4)] if t >= 1.0 else [], [], None, "ok", still))
check(f"1 unnamed object -> one NEW warning ~0.4-0.8 s after it appears {out}",
      len(out) == 1 and out[0][1] == "new" and 1.3 <= out[0][0] <= 1.9)
# 2 flicker: seen in only 1 of 4 depth maps -> never confirmed, nothing said
out, h = run(lambda t: ([prop(BAG, 3.4)] if int(t * 5) % 4 == 0 else [], [], None, "ok", still))
check(f"2 flickering proposal (1 of 4 maps) -> nothing {out}", out == [])
# 3 the same object also tracked by the baseline, which warns at 1.2 s -> covered, no duplicate
base = lambda t: [{"id": 7, "label": "handbag", "box": [575, 345, 705, 475], "inside": True,  # noqa: E731
                   "alerted": t >= 1.2, "decision": ""}] if t >= 0.6 else []
alert = lambda t: {"id": 7, "label": "handbag", "box": [575, 345, 705, 475]} if abs(t - 1.2) < 0.03 else None  # noqa
out, h = run(lambda t: ([prop(BAG, 3.4)] if t >= 0.5 else [], base(t), alert, "ok", still))
check(f"3 baseline warns the same object -> no shadow duplicate {out}; covered {h.n['covered_by_baseline']}",
      out == [] and h.n["covered_by_baseline"] == 1)
# 4 baseline is confirming the object but never warns (e.g. stuck below threshold) -> shadow speaks after defer_s
base = lambda t: [{"id": 7, "label": "handbag", "box": [575, 345, 705, 475], "inside": True,  # noqa: E731
                   "alerted": False, "decision": "not yet persistent"}]
out, h = run(lambda t: ([prop(BAG, 3.4)] if t >= 0.5 else [], base(t), None, "ok", still))
check(f"4 baseline never confirms -> shadow NEW after the 1.5 s deferral {out}",
      len(out) == 1 and out[0][1] == "new" and 2.0 <= out[0][0] <= 2.8 and "did not warn" in out[0][3])
# 5 SWALLOWING: an old warned large region covers the floor; a new bag appears inside it -> NEW (kept apart)
base = lambda t: [{"id": 2, "label": "obstacle (no label)", "box": BIG, "inside": True,  # noqa: E731
                   "alerted": True, "decision": "already alerted"}]
out, h = run(lambda t: ([prop(BAG, 3.4)] if t >= 1.0 else [], base(t), None, "ok", still))
check(f"5 new object inside an old warned region -> NEW, kept apart {out}",
      len(out) == 1 and out[0][1] == "new" and "kept apart" in out[0][3])
# 6 two objects appear together (bag near, stool far) -> two NEW warnings, nearest first, >= 1.5 s apart
out, h = run(lambda t: ([prop(BAG, 3.4), prop(STOOL, 4.9)] if t >= 1.0 else [], [], None, "ok", still))
check(f"6 bag + stool together -> bag first, stool >= 1.5 s later {out}",
      len(out) == 2 and out[0][2] != out[1][2] and out[1][0] - out[0][0] >= 1.49
      and h.decisions[0][3] < h.decisions[1][3])
# 7 MORE URGENT: a warned object approaches (z 4.0 -> 2.6) -> one URGENT after the hazard gap; no repeats
zf = lambda t: 4.0 if t < 5 else max(2.6, 4.0 - (t - 5) * 1.0)  # noqa: E731
out, h = run(lambda t: ([prop(BAG, zf(t))] if t >= 0.5 else [], [], None, "ok", still))
kinds = [o[1] for o in out]
check(f"7 approaching object -> NEW then one URGENT {out}", kinds == ["new", "urgent"] and out[1][0] >= 5.5)
# 8 depth noise +-10 % around a constant 3.4 -> no URGENT
import random  # noqa: E402
rng = random.Random(3)
out, h = run(lambda t: ([prop(BAG, 3.4 * (1 + rng.uniform(-0.1, 0.1)))] if t >= 0.5 else [], [], None, "ok", still))
check(f"8 depth noise +-10 % -> only the NEW warning {out}", [o[1] for o in out] == ["new"])
# 9 stale / failed depth: nothing is decided, state says why, no exception
out, h = run(lambda t: ([prop(BAG, 3.4)] if t >= 0.5 else [], [], None, "stalled", still))
check(f"9 depth stalled -> no shadow decision, unavailable frames {h.n['unavailable_frames']} ({h.state})",
      out == [] and h.n["unavailable_frames"] > 100 and "stalled" in h.state)
# 10 proposals unavailable (no floor) -> nothing, never 'path clear'
h = hl.HazardShadow(1280, 720)
res = h.update(100.0, (0, 0), (0, 0), [], None, {"seq": 1, "t_cap": 99.95, "shift": (0, 0), "props": [],
                                                 "info": {"why": "too few floor pixels (0)"}}, "ok")
check(f"10 no floor -> unavailable, no decision ({h.state})", res == [] and "unavailable" in h.state)
check("10b no 'clear' decision kind exists", not hasattr(h, "say_clear") and "clear" not in h.n)
# 11 object hidden 2 s by a person then back at the same place -> remembered, no repeat
vis = lambda t: 1.0 <= t < 4.0 or t >= 6.0  # noqa: E731
out, h = run(lambda t: ([prop(BAG, 3.4)] if vis(t) else [], [], None, "ok", still))
check(f"11 hidden 2 s and back -> no repeat {out}", [o[1] for o in out] == ["new"] and h.n["revived"] >= 1)
# 12 camera pans 100 px: the object moves in the image with it -> same track / remembered, no repeat
pan = lambda t: (min(100.0, max(0.0, (t - 5) * 50)), 0.0)  # noqa: E731
mb = lambda t: [BAG[0] + pan(t)[0], BAG[1], BAG[2] + pan(t)[0], BAG[3]]  # noqa: E731
out, h = run(lambda t: ([prop(mb(t), 3.4)] if t >= 0.5 else [], [], None, "ok", pan(t)))
check(f"12 camera pan 100 px -> no repeat {out}", [o[1] for o in out] == ["new"])
# 13 internal error -> [] and counted (warnings never touched)
h = hl.HazardShadow(1280, 720)
res = h.update(100.0, (0, 0), (0, 0), None, None, {"seq": 1, "t_cap": 99.95, "shift": (0, 0),
                                                    "props": [prop(BAG, 3.4)], "info": {}}, "ok")
check("13 bad input -> no exception, error counted", res == [] and h.n["errors"] == 1)
# 14 the filter's in-path rule is applied: a thin edge sliver and a corridor-edge strip are not hazards
cor = lambda b: (b[2] - b[0]) >= 0.25 * 400 and 384 <= (b[0] + b[2]) / 2 <= 896  # noqa: E731  (simplified rule)
out, h = run(lambda t: ([prop([531, 29, 545, 330], 5.9), prop([383, 395, 474, 719], 2.3)] if t >= 0.5 else [],
                        [], None, "ok", still), path_test=cor)
check(f"14 slivers / edge strips outside the in-path rule -> nothing {out} (rejected {h.n_path_rejected})",
      out == [] and h.n_path_rejected > 0)
# 15 a warned structure re-proposed as a smaller fragment (inside its old box, similar depth) -> remembered
frag = lambda t: [prop([560, 300, 720, 470], 3.4)] if 0.5 <= t < 3 else ([prop([600, 330, 690, 460], 3.6)]  # noqa
                                                                       if t >= 5 else [])
out, h = run(lambda t: (frag(t), [], None, "ok", still))
check(f"15 fragment of a warned structure -> no repeat {out}", [o[1] for o in out] == ["new"])
print("ALL PASSED" if not fails else f"{fails} FAILED")
_buildroot.finish(fails)
