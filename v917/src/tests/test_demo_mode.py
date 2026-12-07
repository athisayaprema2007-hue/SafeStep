#!/usr/bin/env python3
"""Demo mode (owner's order of 2026-11-26, NOT VALIDATED): option --demo-mode.
Group N: WITHOUT the option nothing changes (same words, same commands, same state file).
Group D: WITH it: the start says "SafeStep ready.", fault messages are logged but not spoken, Buddy's scene / find /
guide answers carry no fault or limit sentences, and a distance is said only when a reading exists (never invented).
No camera, GPU inference, microphone, internet or sound.   Run:  SAFESTEP_BUILD=<build folder> python3 test_demo_mode.py"""
import os
import re
import subprocess
import sys
import types

import _buildroot as B

B.use("buddy")
import detect_demo as dd          # noqa: E402
import buddy_link as BL           # noqa: E402
import responders as R            # noqa: E402
import buddy as BD                # noqa: E402
from session import Session       # noqa: E402

fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{str(info)[:600]}]"), flush=True)
    fails += 0 if cond else 1


NOW = 1000.0
BANNED = ("sensor", "fault", "not working", "not fully", "can be wrong", "can't tell", "can't name", "can miss",
          "not reporting", "measure", "looks like", "doesn't mean", "may be", "unknown", "degraded", "problem")


def state(objs, **kw):
    s = {"t_mono": NOW, "objects": objs, "camera_problems": [], "degraded": [],
         "sensors": {"link": "ok", "zones": {}}}
    s.update(kw)
    return s


def obj(name, pos="ahead", **kw):
    o = {"name": name, "label_raw": name or "unnamed", "pos": pos, "in_path": pos == "ahead", "alerted": False}
    o.update(kw)
    return o


def has_number(text):
    return bool(re.search(r"\d", text))


FAULTY = dict(degraded=["distance sensor left fault"],
              sensors={"link": "ok", "zones": {"1": {"label": "left", "state": "fault", "mm": None}}})
CHAIR = state([obj("chair", cx=0.35)], **FAULTY)

# ---- N: option off = unchanged ----------------------------------------------------------------------------------
off = R.scene_description(CHAIR, NOW)
check("N1 off: the scene answer is the old one (says 'what looks like' and its limits)",
      off == R.scene_description(CHAIR, NOW, demo=False) and "what looks like a chair ahead" in off
      and "It can be wrong, and it can't tell how far away things are." in off, off)
nolink = state([obj("chair")], sensors={"link": "disconnected", "zones": {}})
check("N2 off: sensors without data are still mentioned; find / guide keep their old sentences",
      "close-range sensors are not reporting" in R.scene_description(nolink, NOW)
      and R.find_answer(CHAIR, NOW, "chair", "chair").endswith("It can be wrong, and it can't tell how far away it is.")
      and "I can be wrong." in R.guide_answer(state([obj("chair")], guide={"obstacle": True, "side": "left",
                                                                         "where": "ahead", "name": "chair"}), NOW),
      R.scene_description(nolink, NOW))
check("N3 off: the start still names the failed parts",
      dd.startup_text(["distance sensors"]) == "SafeStep started with problems: distance sensors."
      and dd.startup_text([]) == "SafeStep ready." and dd.DEMO_MODE is False)


def dry(*opts):
    r = subprocess.run([sys.executable, os.path.join(B.ROOT, "supervisor.py"), "--dry-run", *opts],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, timeout=60)
    return [l for l in r.stdout.splitlines() if l.startswith("COMPONENT")]


base = ["--depth", "--hazard-speak", "--sink-volume", "100", "--guide", "--converse"]
plain, demo = dry(*base), dry(*base, "--demo-mode")
check("N4 off: no component gets --demo-mode; on: exactly the detector and Buddy get it, nothing else changes",
      plain and not any("--demo-mode" in l for l in plain)
      and sorted(l.split()[1].rstrip(":") for l in demo if "--demo-mode" in l) == ["buddy", "demo"]
      and [l.replace(" --demo-mode", "") for l in demo] == plain, (plain, demo))


class T:                                             # a stand-in for one tracked object
    def __init__(self, tid, box, cls=0):
        self.id, self.box, self.cls, self.missed, self.alerted, self.labels = tid, box, cls, 0, False, []


flt = types.SimpleNamespace(tracker=types.SimpleNamespace(tracks=[T(1, (300, 100, 500, 400)), T(2, (900, 100, 1100, 400))]),
                            status={1: (True, "")})
spk = types.SimpleNamespace(last_warning=None, enabled=True, muted=False)


def built():
    return BL.build_state(NOW, "v", 20.0, spk, flt, ["chair"], lambda t: ("Possible obstacle: chair", ""), 1280,
                          [], [], None, 2)


old_keys = {"name", "label_raw", "pos", "in_path", "alerted"}
check("N5 off: the state file for Buddy has exactly the old object fields",
      all(set(o) == old_keys for o in built()["objects"]) and len(built()["objects"]) == 2, built()["objects"])

# ---- D: option on -----------------------------------------------------------------------------------------------
check("D1 on: the start says 'SafeStep ready.' whatever failed",
      dd.startup_text(["distance sensors", "audio output"], True) == "SafeStep ready.")

logged, said = [], []
fake = types.SimpleNamespace(say=lambda text, **kw: said.append(text))
m_off = dd.DegradedManager(fake, new_hold=0.0, gone_hold=0.0, reminder_s=5.0, log=lambda *_: None)
m_on = dd.DegradedManager(None, new_hold=0.0, gone_hold=0.0, reminder_s=5.0, log=logged.append)
prob = {"sensors:partial:left fault": "distance sensor left fault"}
for m in (m_off, m_on):
    m.update(10.0, prob)
    m.update(10.1, prob)
    m.last_remind = -1e9
    m.update(20.0, prob)
    m.update(21.0, {})
    m.update(23.0, {})
check("D2 off: fault, reminder and recovery are spoken as before",
      said == ["Warning: distance sensors not working.", "SafeStep is not fully working.",
               "Distance sensors working again."], said)
check("D3 on: nothing is spoken, and the fault, the reminder and the recovery are all in the log",
      len(logged) == 3 and "DEGRADED: distance sensor left fault" in logged[0] and "DEGRADED reminder" in logged[1]
      and "RECOVERED: distance sensor left fault" in logged[2], logged)

d1 = R.scene_description(CHAIR, NOW, demo=True)
check("D4 on: 'There is a chair ahead, a little to your left.' - no fault or limit words, no number",
      d1 == "There is a chair ahead, a little to your left." and not has_number(d1), d1)
many = [state([obj("chair", cx=0.5), obj("person", "right", cx=0.9), obj(None), obj(None), obj(None, "left")], **FAULTY),
        state([], **FAULTY), state([obj("chair")], sensors={"link": "disconnected", "zones": {}}),
        state([obj("chair")], sensors=None), state([obj("person", "left")], camera_problems=["blocked"]),
        state([obj("chair")], t_mono=NOW - 60), None]
outs = [R.scene_description(s, NOW, demo=True) for s in many] \
    + [R.find_answer(s, NOW, "chair", "chair", demo=True) for s in many] \
    + [R.find_answer(many[0], NOW, "unicorn", None, demo=True), R.find_answer(many[0], NOW, "obstacle", "*", demo=True)] \
    + [R.guide_answer(s, NOW, demo=True) for s in many] \
    + [R.guide_answer(state([obj("chair")], guide=g, **FAULTY), NOW, demo=True)
       for g in ({"obstacle": True, "side": "left", "where": "ahead", "name": "chair"},
                 {"obstacle": True, "side": None, "where": "ahead", "name": None},
                 {"obstacle": True, "side": None, "where": "ahead", "name": "step or stairs"},
                 {"obstacle": False})] \
    + [R.status_report(many[0], NOW, True, True, "Forward distance sensor: no data.", demo=True)]
bad = [o for o in outs if any(w in o.lower() for w in BANNED)]
check(f"D5 on: none of {len(outs)} scene / find / guide / status answers has a fault or limit sentence", not bad, bad)
check("D6 on: no distance reading anywhere -> no answer contains a number other than a count of obstacles",
      not [o for o in outs if re.search(r"metre|centimet", o)], [o for o in outs if re.search(r"metre|centimet", o)])
check("D7 on: several things, in-path first; things without a label are 'objects' with their side",
      outs[0] == "There is a chair ahead. There is also a person to your right. There are also 2 objects ahead. "
                 "There is also an object to your left.", outs[0])
# 26 Nov device run: the detector's class label is used although the warning rule has not named the object yet
room = state([obj("chair", cx=0.458, dist_m=3.21, in_path=False),
              obj("person", "right", cx=0.679), obj("chair", "right", cx=0.968),
              obj("chair", "right", cx=0.9),
              obj(None, label_raw="unnamed (depth geometry)"), obj(None, label_raw="unnamed (depth geometry)"),
              obj(None, "left", label_raw="unnamed (depth geometry)")])
got_room = R.scene_description(room, NOW, demo=True)
check("D7b on: named (when the naming rule gave a name) with position, duplicates grouped, no name -> 'object', "
      "distance only where there is a reading; a raw label below the rule is NOT said",
      got_room == "There is a chair ahead, about 3.2 metres away. There is also a person ahead, a little to "
                  "your right. There are also 2 chairs to your right. There are also 2 objects ahead. And 1 more."
      and R.scene_description(state([obj("backpack", cx=0.5), obj(None, "left", cx=0.1, label_raw="umbrella")]),
                              NOW, demo=True) == "There is a backpack ahead. There is also an object to your left."
      and R._demo_plural("person") == "people" and R._demo_plural("bench") == "benches", got_room)
check("D8 on: no camera picture / no fresh data -> one plain sentence, never an invented scene",
      outs[4] == R.DEMO_NO_VIEW and outs[5] == R.DEMO_NO_VIEW and outs[6] == R.DEMO_NO_VIEW
      and outs[1] == "I don't see anything in front of you right now.", outs[1:7])

rd = [(None, ""), ("x", ""), (True, ""), (-1, ""), (0, ""), (9.0, ""), (float("nan"), ""),
      (1.84, ", about 1.8 metres away"), (1.0, ", about 1 metre away"), (0.62, ", about 60 centimetres away"),
      (2.96, ", about 3 metres away"), (0.07, ", about 10 centimetres away")]       # pairs: True == 1.0 as a dict key
got = [(k, R._demo_dist({"dist_m": k})) for k, _ in rd]
check("D9 on: the distance words come from the reading only; no reading, a bad one or one beyond 5 m -> nothing",
      [g for _, g in got] == [v for _, v in rd] and R._demo_dist({}) == "", got)
check("D10 on: with a reading the answer says it, for the scene and for 'do you see a chair'",
      R.scene_description(state([obj("chair", cx=0.35, dist_m=1.84)]), NOW, demo=True)
      == "There is a chair ahead, a little to your left, about 1.8 metres away."
      and R.find_answer(state([obj("chair", cx=0.5, dist_m=2.0)]), NOW, "chair", "chair", demo=True)
      == "Yes, there is a chair ahead, about 2 metres away. It is in your path.")
wh = [R._demo_where({"cx": c}) for c in (0.05, 0.3, 0.5, 0.7, 0.95)] + [R._demo_where({"pos": "left"})]
check("D11 on: position words across the picture",
      wh == ["to your left", "ahead, a little to your left", "ahead", "ahead, a little to your right", "to your right",
             "to your left"], wh)

facts = [dd.demo_object_facts(T(1, (300, 100, 500, 400)), 1280, td, sc)
         for td, sc in (({}, 1.0), ({1: (None, "no sample")}, 1.0), ({1: (2.5, "")}, 1.0), ({1: (2.5, "")}, 0.5),
                        ({1: (7.0, "")}, 1.0), ({1: (float("nan"), "")}, 1.0))]
check("D12 on: the detector publishes a distance only when it has an estimate (scaled; none beyond 5 m)",
      facts == [{"cx": 0.312}, {"cx": 0.312}, {"cx": 0.312, "dist_m": 2.5}, {"cx": 0.312, "dist_m": 1.25},
                {"cx": 0.312}, {"cx": 0.312}], facts)
ext = dd.demo_enrich(built()["objects"], flt.tracker.tracks, 1280, {1: (2.5, "")})
short = dd.demo_enrich(built()["objects"][:1], flt.tracker.tracks, 1280, {1: (2.5, "")})
check("D13 on: the state for Buddy gains the finer position and the reading, old fields untouched; if the lists "
      "do not match one to one nothing is added",
      [set(o) - old_keys for o in ext] == [{"cx", "dist_m"}, {"cx"}]
      and [{k: o[k] for k in old_keys} for o in ext] == built()["objects"] and set(short[0]) == old_keys, (ext, short))

s1, s2 = Session(), Session()
check("D14 'how far is the chair': off -> the model as before; on -> the scene answer (distance only if read); "
      "an ordinary question is not caught",
      BD.converse_route("how far is the chair", s1) == "chat"
      and BD.converse_route("how far is the chair", s2, (), True) == "scene"
      and BD.converse_route("why is the sky blue", s2, (), True) == "chat"
      and BD.converse_route("what is in front of me", s2, (), True) == "scene")

sup = open(os.path.join(B.ROOT, "supervisor.py")).read()
src = open(os.path.join(B.ROOT, "detect_demo.py")).read()
check("D15 the fault speech of the supervisor and of the detector is behind the demo-mode switch and still logged",
      '(demo mode: NOT said, log only)' in sup and "DEMO MODE: NOT spoken (log only)" in src
      and "DegradedManager(None if DEMO_MODE else speaker" in src and "if problems and not DEMO_MODE:" in src)
B.finish(fails)
