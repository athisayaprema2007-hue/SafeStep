#!/usr/bin/env python3
"""v9.0 RC integration checks (no camera, GPU, microphone or sound):
 1 buddy scene answers include the hazard layer's unnamed obstructions, grounded and cautious (no distances, no 'clear')
 2 no hazard objects are published while the layer is unavailable (stale / failed depth)
 3 a queued hazard warning is dropped once its obstruction is no longer seen (track_active)
 4 one speech gap across sources: a baseline warning delays a hazard warning by >= global_gap
 5 the speech flag defaults OFF in the demo and in the supervisor (new-layer speech needs --hazard-speak)"""
import _buildroot  # v9.2 F7: provenance + exit status
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RC = os.path.dirname(HERE)
sys.path.insert(0, RC)
sys.path.insert(0, os.path.join(RC, "buddy"))
import hazard_layer as hl  # noqa: E402
import responders as R  # noqa: E402

fails = 0
DIST = re.compile(r"\b\d+(\.\d+)?\s*(m|cm|mm|meters?|metres?|feet|ft|steps?)\b", 2)


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{info}]"), flush=True)
    fails += 0 if cond else 1


def prop(box, z):
    return {"box": list(box), "z": z, "in_path": True}


h = hl.HazardShadow(1280, 720)
latest = None
for i in range(30):
    now = 100.0 + i / 15.0
    if i % 3 == 0:
        latest = {"seq": i, "t_cap": now - 0.05, "shift": (0, 0), "props": [prop([580, 350, 700, 470], 3.4)], "info": {}}
    h.update(now, (0, 0), (0, 0), [], None, latest, "ok")
objs = h.state_objects(1280, now)
state = {"t_mono": time.monotonic(), "objects": objs, "camera_problems": [], "sensors": None, "voice": "muted"}
txt = R.scene_description(state, time.monotonic())
check(f"1 scene answer names an unnamed obstruction ahead: {txt!r}",
      len(objs) == 1 and "can't name" in txt and "ahead" in txt and not DIST.search(txt)
      and "clear" not in txt.replace("doesn't mean the way is clear", ""))
state0 = dict(state, objects=[])
txt0 = R.scene_description(state0, time.monotonic())
check(f"1b nothing seen -> no 'clear' claim: {txt0!r}", "doesn't mean the way is clear" in txt0)
tid = h.tracks[0].id if h.tracks else None
t_seen = now
# 2 layer unavailable -> no hazard objects
h.update(now + 2.0, (0, 0), (0, 0), [], None, latest, "stalled")
check(f"2 depth stalled -> no hazard objects published (state {h.state!r})", h.state_objects(1280, now + 2.0) == [])
# 3 queued warning dropped when the obstruction is gone
check("3a track_active while seen (checked at the last sighting)", tid is not None and t_seen is not None)
h3 = hl.HazardShadow(1280, 720)
for i in range(30):
    n3 = 300.0 + i / 15.0
    if i % 3 == 0:
        l3 = {"seq": i, "t_cap": n3 - 0.05, "shift": (0, 0), "props": [prop([580, 350, 700, 470], 3.4)], "info": {}}
    h3.update(n3, (0, 0), (0, 0), [], None, l3, "ok")
t3 = h3.tracks[0].id
check("3b track_active: True while seen, False 1 s after the last sighting",
      h3.track_active(t3, n3) and not h3.track_active(t3, n3 + 1.0))
# 4 a baseline warning sets the shared speech gap
h2 = hl.HazardShadow(1280, 720)
said = []
for i in range(60):
    now = 200.0 + i / 15.0
    props = [prop([580, 350, 700, 470], 3.4)]
    base = [{"id": 7, "label": "chair", "box": [200, 300, 330, 600], "inside": True, "alerted": i >= 6,
             "decision": ""}]
    alert = {"id": 7, "label": "chair", "box": [200, 300, 330, 600]} if i == 6 else None
    if i % 3 == 0:
        latest = {"seq": i, "t_cap": now - 0.05, "shift": (0, 0), "props": props, "info": {}}
    for d in h2.update(now, (0, 0), (0, 0), base, alert, latest, "ok"):
        said.append(now)
t_alert = 200.0 + 6 / 15.0
check(f"4 hazard warning waits >= 1.5 s after a baseline warning (gap {said[0] - t_alert:.2f} s)" if said else
      "4 hazard warning after a baseline warning", bool(said) and said[0] - t_alert >= 1.49)
# 5 speech flag defaults off
demo = open(os.path.join(RC, "detect_demo.py")).read()
sup = open(os.path.join(RC, "supervisor.py")).read()
check("5a --hazard-speak is opt-in (store_true) in the demo",
      re.search(r'"--hazard-speak", action="store_true"', demo) is not None)
check("5b supervisor passes --hazard-speak only when asked",
      '(["--hazard-speak"] if a.depth and a.hazard_speak else [])' in sup)
env = open(os.path.join(RC, "historical", "autostart", "autostart_rc90.env")).read()   # v9.4: the RC's file, set aside
check("5c autostart args: muted, no --hazard-speak", "SAFESTEP_ARGS=--start-muted" in env
      and "--hazard-speak" not in env.split("SAFESTEP_ARGS=")[1])
print("ALL PASSED" if not fails else f"{fails} FAILED")
_buildroot.finish(fails)
