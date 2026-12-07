#!/usr/bin/env python3
"""v9.17 (owner's order of 2026-11-25, NOT VALIDATED): --guide ("Move left." / "Move right."), --converse (Buddy
listens all the time: "hey buddy" / "bye"), the weather / find / guide answers.
Group F shows that WITHOUT the new flags nothing changes (same supervisor commands as v9.16.1, same Buddy routing,
the movement gate of v9.1 untouched). Group G checks the side rule and the wording. Group B checks Buddy's new
routing, answers and the wake / sleep logic with a stand-in for the microphone and the voice.
No camera, GPU inference, microphone, internet or sound.   Run:  SAFESTEP_BUILD=<build folder> python3 test_v917.py"""
import argparse
import os
import re
import subprocess
import sys

import numpy as np

import _buildroot as B

B.use("buddy")
import detect_demo as dd          # noqa: E402
import route_guidance as rg       # noqa: E402
import responders as R            # noqa: E402
import weather as W               # noqa: E402
import buddy as BD                # noqa: E402
from session import Session       # noqa: E402

fails = 0
REF = os.path.expanduser("~/safestep/v916_final/dev_v916")      # v9.16 exactly as delivered (never run from here)


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{str(info)[:480]}]"), flush=True)
    fails += 0 if cond else 1


yes, no = (lambda c: True), (lambda c: False)
TEXTS = ["Obstacle ahead. Please pause.", "Possible chair on your left. Please pause.",
         "Possible step or stairs ahead. Please pause.", "Obstacle ahead", "Warning, Obstacle ahead. Please pause."]

# ---- F: flags off = unchanged -----------------------------------------------------------------------------------
bad = [(t, s) for t in TEXTS for s in (None, "left", "right") for k in ("new", "urgent")
       if dd.spoken_with_guidance(t, s, False, yes, k) is not t]
check("F1 guide off: the wording function returns the very same text", not bad, bad)


def dry(root, *opts):
    r = subprocess.run([sys.executable, os.path.join(root, "supervisor.py"), "--dry-run", *opts],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, timeout=60)
    return [l.replace(root, "<BUILD>") for l in r.stdout.splitlines() if l.startswith("COMPONENT")]


for opts in (["--depth"], ["--depth", "--hazard-speak", "--sink-volume", "100"], ["--depth", "--chat"],
             ["--depth", "--hazard-speak", "--speak-distance", "--distance-scale", "0.56"], []):
    mine = dry(B.ROOT, *opts)
    check(f"F2 flags off, supervisor {' '.join(opts) or '(no options)'}: no v9.17 option reaches any component",
          mine and not any("--guide" in l or "--converse" in l for l in mine), mine)
    if os.path.isfile(os.path.join(REF, "supervisor.py")):
        if "--speak-distance" in opts:               # that option did not exist in the delivered v9.16
            continue
        check(f"F3 flags off, supervisor {' '.join(opts) or '(no options)'}: commands identical to v9.16 as "
              f"delivered", mine == dry(REF, *opts), (mine, dry(REF, *opts)))
    else:
        check("F3 reference build v916_final is available for the comparison", False, REF)
base = dry(B.ROOT, "--depth", "--hazard-speak")
g = dry(B.ROOT, "--depth", "--hazard-speak", "--guide")
check("F4 --guide: the demo and Buddy each get --guide and nothing else changes",
      [l.replace(" --guide", "") for l in g] == base and sum("--guide" in l for l in g) == 2, g)
c = dry(B.ROOT, "--depth", "--hazard-speak", "--converse")
check("F5 --converse: the conversation model is started and Buddy gets --converse (no '--llm-url ')",
      any(l.startswith("COMPONENT llm:") for l in c)
      and any(l.startswith("COMPONENT buddy:") and l.rstrip().endswith("--converse") for l in c)
      # 25 Nov evening (owner: warnings interrupt Buddy, Buddy resumes; longer history): with --converse the demo
      # also gets --buddy-resume and the model a 2048 context. Expectation changed from "demo line identical".
      and [l.replace(" --buddy-resume", "") for l in c if l.startswith("COMPONENT demo:")]
      == [l for l in base if l.startswith("COMPONENT demo:")]
      and any(l.startswith("COMPONENT demo:") and "--buddy-resume" in l for l in c)
      and any(l.startswith("COMPONENT llm:") and " -c 2048 " in l for l in c)
      and not any("--buddy-resume" in l or " -c 2048 " in l for l in base), c)

old = {"which way should i go": "safety", "can you guide me": "safety", "guide me": "safety",
       "what is the weather": "chat", "do you see a chair": "chat", "is there a person": "chat",
       "what do you see": "scene", "stop": "stop", "tell me a joke": "chat", "is it safe to cross": "safety"}
got = {k: R.classify(k) for k in old}
check("F6 Buddy's routing without the new intents is as before (guide questions are still refused)", got == old, got)
check("F7 the v9.1 movement gate is untouched: suggest() gives no direction, CLEARANCE_VALIDATED is False",
      rg.CLEARANCE_VALIDATED is False
      and rg.suggest([{"box": [600, 400, 700, 600]}], floor_mask=np.ones((10, 10)), scale_m_per_px=0.01)[0] is None)

src = open(os.path.join(B.ROOT, "detect_demo.py"), encoding="utf-8").read().splitlines()
start = next(i for i, l in enumerate(src) if l.startswith("def main("))
uses = [i for i, l in enumerate(src) if i > start and re.search(r"spoken_with_guidance\(|guide_phrases\(|"
                                                                 r"guide_side\(", l)]
ungated = []
for i in uses:
    ind = len(src[i]) - len(src[i].lstrip())
    gate = [j for j in range(max(start, i - 14), i + 1)
            if src[j].strip().startswith("if args.guide") and len(src[j]) - len(src[j].lstrip()) < ind]
    if not gate:
        ungated.append((i + 1, src[i].strip()[:80]))
check("F8 every use of the guidance code in main() is inside `if args.guide ...:`", uses and not ungated,
      ungated or "no use found")
check("F9 --guide and --converse are plain switches that are off unless given",
      any('"--guide", action="store_true"' in l for l in src)
      and BD.converse_step.__doc__ is not None)

# ---- G: the side rule and the wording ---------------------------------------------------------------------------
W_, H_ = 1280, 720
FLOOR, OTHER, UNKNOWN = 1, 0, 3
lab = np.full((72, 128), FLOOR, np.uint8)
rep = rg.lane_report(lab, W_, H_, 500)
check("G1 floor on both sides: both open; ahead -> right (tie), left obstacle -> right, right obstacle -> left",
      rep["left"]["free"] and rep["right"]["free"] and rg.choose_side("ahead", rep) == "right"
      and rg.choose_side("left", rep) == "right" and rg.choose_side("right", rep) == "left", rep)
l2 = lab.copy(); l2[:, 82:] = OTHER
rep = rg.lane_report(l2, W_, H_, 500)
check("G2 no floor on the right: ahead -> left; an obstacle on the left gets NO direction (only right could help)",
      not rep["right"]["free"] and rg.choose_side("ahead", rep) == "left" and rg.choose_side("left", rep) is None, rep)
l3 = lab.copy(); l3[:, :46] = UNKNOWN; l3[:, 82:] = UNKNOWN
rep = rg.lane_report(l3, W_, H_, 500)
check("G3 unknown floor is NOT open: no side at all", rg.choose_side("ahead", rep) is None
      and not rep["left"]["free"] and not rep["right"]["free"], rep)
l4 = lab.copy(); l4[40:, 5:46:2] = OTHER                      # about half of the left side is not floor
rep = rg.lane_report(l4, W_, H_, 500)
check("G4 a side with floor on less than 75 % is not open", not rep["left"]["free"] and rep["right"]["free"], rep)
rep = rg.lane_report(lab, W_, H_, 500, boxes=[(900, 300, 1100, 650)])
check("G5 a tracked object standing in the right side blocks it: ahead -> left",
      not rep["right"]["free"] and rg.choose_side("ahead", rep) == "left", rep)
rep = rg.lane_report(lab, W_, H_, 600, boxes=[(900, 100, 1100, 300)])
check("G6 an object whose base is farther away than the obstruction does not block the side", rep["right"]["free"], rep)
rep = rg.lane_report(lab, W_, H_, 500, near=["right"])
check("G7 the close-range sensor on a side reading something blocks that side",
      not rep["right"]["free"] and rg.choose_side("left", rep) is None, rep)
rep = rg.lane_report(None, W_, H_, 500)
check("G8 no floor picture: no side, and broken inputs never raise",
      rg.choose_side("ahead", rep) is None and rg.choose_side("ahead", None) is None
      and rg.choose_side("ahead", {"left": {}}) is None
      and rg.lane_report("x", W_, H_, "y")["left"]["free"] is False)

check("G9 wording: only the ending changes",
      dd.spoken_with_guidance(TEXTS[0], "right", True, yes) == "Obstacle ahead. Move right."
      and dd.spoken_with_guidance(TEXTS[1], "right", True, yes) == "Possible chair on your left. Move right."
      and dd.spoken_with_guidance("Possible chair ahead, about 2 metres. Please pause.", "left", True, yes)
      == "Possible chair ahead, about 2 metres. Move left.")
check("G10 no side chosen: 'Please pause.' is kept", all(dd.spoken_with_guidance(t, None, True, yes) is t for t in TEXTS))
check("G11 steps or stairs are never walked around: 'Please pause.' is kept",
      dd.spoken_with_guidance(TEXTS[2], "left", True, yes) is TEXTS[2])
check("G12 urgent decisions and plain wording are never changed",
      dd.spoken_with_guidance(TEXTS[0], "left", True, yes, "urgent") is TEXTS[0]
      and dd.spoken_with_guidance(TEXTS[3], "left", True, yes) is TEXTS[3])


def boom(c):
    raise RuntimeError("cache unavailable")


check("G13 a phrase that is not rendered yet, or a failing cache: the plain warning is spoken, nothing waits",
      dd.spoken_with_guidance(TEXTS[0], "left", True, no) is TEXTS[0]
      and dd.spoken_with_guidance(TEXTS[0], "left", True, boom) is TEXTS[0])
gp, gpd = dd.guide_phrases(dd.COCO[:80]), dd.guide_phrases(dd.COCO[:80], True)
check("G14 pre-rendered list: every subject x place x side (486), plus the 180 distance forms when both are on",
      len(gp) == 486 == len(set(gp)) and len(gpd) == 666 == len(set(gpd))
      and "Possible chair ahead. Move right." in gp and not [p for p in gp if "stairs" in p]
      and "Obstacle on your left, about 2 metres. Move right." in gpd, (len(gp), len(gpd)))


class _T:
    def __init__(self, box, missed=0):
        self.box, self.missed = box, missed


class _Flt:
    class tracker:
        tracks = [_T((900, 300, 1100, 650)), _T((100, 300, 300, 650), missed=3)]


class _FS:
    pass


_FS.lab = lab
side, rep = dd.guide_side((560, 200, 720, 520), "ahead", _FS, _Flt, None, W_, H_)
check("G15 guide_side() in the main program: live tracks block, missed tracks do not, no sensors is fine",
      side == "left" and rep["left"]["free"] and not rep["right"]["free"], (side, rep))
check("G16 guide_side() never raises", dd.guide_side(None, "ahead", None, None, None, 0, 0)[0] is None)

# ---- B: Buddy ----------------------------------------------------------------------------------------------------
X = ("weather", "find", "guide")
new = {"which way should i go": "guide", "can you guide me": "guide", "where should i go": "guide",
       "should i move left or right": "guide", "what is the weather": "weather", "will it rain today": "weather",
       "do you see a chair": "find", "is there a person": "find", "where is the table": "find",
       "is there time for tea": "chat", "what do you see": "scene", "what is in front of me": "scene",
       "stop": "stop", "repeat the warning": "repeat_warning", "say that again": "repeat",
       "tell me a joke": "chat", "how far is it": "safety", "is it safe to cross": "safety"}
got = {k: R.classify(k, None, 1e9, X) for k in new}
check("B1 new intents (only when asked for); stop / repeat keep their priority; distance and safety stay refused",
      got == new, {k: v for k, v in got.items() if new[k] != v})
check("B2 a weather follow-up within 90 s goes back to the weather; later, or after another topic, it does not",
      R.classify("what about tomorrow", "weather", 10.0, X) == "weather"
      and R.classify("what about tomorrow", "weather", 200.0, X) == "chat"
      and R.classify("what about tomorrow", "chat", 10.0, X) == "chat")
check("B3 only the guide intent can be switched on alone (guide without conversation mode)",
      R.classify("can you guide me", None, 1e9, ("guide",)) == "guide"
      and R.classify("what is the weather", None, 1e9, ("guide",)) == "chat")

st = {"t_mono": 100.0, "objects": [{"name": "chair", "label_raw": "chair", "pos": "ahead", "in_path": True},
                                   {"name": None, "label_raw": "person", "pos": "left", "in_path": False}],
      "guide": {"obstacle": True, "name": "chair", "where": "ahead", "side": "right", "lanes": {}}}
CLEAR = re.compile(r"\b(path|way|road|it) (is|looks) (clear|safe)\b|\bsafe to\b|\bnothing (ahead|in your way)\b", re.I)
a1 = R.find_answer(st, 100.0, "chair", "chair")
a2 = R.find_answer(st, 100.0, "person", "person")
a3 = R.find_answer(st, 100.0, "dog", "dog")
check("B4 'do you see a chair': yes with where and the limits; an untrusted label still counts as 'looks like'; "
      "absent = 'I don't see ... can miss things'",
      a1.startswith("Yes, the camera shows what looks like a chair ahead of you.") and "It is in your path." in a1
      and "can be wrong" in a1 and "a person to your left" in a2
      and a3 == "I don't see a dog right now. The camera can miss things.", (a1, a2, a3))
check("B5 an object the camera has no name for (door), and no state at all, are said honestly",
      "no name for a door" in R.find_answer(st, 100.0, "door", None)
      and "SafeStep is not running" in R.find_answer(None, 100.0, "chair", "chair"))
g1 = R.guide_answer(st, 100.0)
st2 = dict(st, guide=dict(st["guide"], side=None))
g2 = R.guide_answer(st2, 100.0)
st3 = {"t_mono": 100.0, "objects": [], "guide": {"obstacle": False, "name": None, "where": None, "side": None}}
g3 = R.guide_answer(st3, 100.0)
st4 = dict(st, guide=dict(st["guide"], name="step or stairs", side=None))
g4 = R.guide_answer(st4, 100.0)
g5 = R.guide_answer({k: v for k, v in st.items() if k != "guide"}, 100.0)
g6 = R.guide_answer(dict(st, t_mono=0.0), 100.0)
check("B6 'can you guide me': a side only when the demo chose one; otherwise pause; stairs = stop",
      "move right, slowly" in g1 and "I can be wrong" in g1 and g2.endswith("Please pause.") and "open side" in g2
      and "Please stop" in g4 and "Move" not in g4, (g1, g2, g4))
check("B7 no obstacle shown is NOT called clear; stale state or guidance off = no direction",
      "can miss things" in g3 and "switched off" in g5 and "move" not in g5.lower().replace("moving", "")
      and g6.endswith("Please pause."), (g3, g5, g6))
check("B8 none of these answers calls the way clear or safe",
      not [a for a in (a1, a2, a3, g1, g2, g3, g4, g5, g6) if CLEAR.search(a)])

steps = [(False, "what is the time", 0.9, (False, "ignore")), (False, "hey buddy", 0.9, (True, "wake")),
         (False, "hey buddy", 0.3, (False, "ignore")), (False, "hey body what is ahead", 0.9, (True, "ask")),
         (False, "bye", 0.9, (False, "ignore")), (False, "buddy", 0.9, (False, "ignore")),
         (False, "body is here", 0.9, (False, "ignore")), (True, "what is ahead", 0.9, (True, "ask")),
         (True, "bye", 0.9, (False, "sleep")), (True, "okay bye buddy", 0.9, (False, "sleep")),
         (True, "by", 0.9, (False, "sleep")), (True, "goodbye", 0.9, (False, "sleep")),
         (True, "hey buddy", 0.9, (True, "wake")), (True, "stand by me", 0.9, (True, "ask")),
         (True, "", 0.9, (True, "ignore"))]
got = [(BD.converse_step(aw, t, cf)[:2]) for aw, t, cf, _ in steps]
check("B9 wake / sleep logic: asleep only 'hey buddy' does anything; awake 'bye' sends Buddy to sleep",
      got == [w for *_, w in steps], [(s[1], g_) for s, g_ in zip(steps, got) if g_ != s[3]])
check("B10 'hey buddy <question>' asks the question itself",
      BD.converse_step(False, "hey buddy do you see a chair", 0.9) == (True, "ask", "do you see a chair"))

# the Buddy object without microphone, voice or model: what is SAID for a short conversation
b = BD.Buddy.__new__(BD.Buddy)
b.a = argparse.Namespace(wake_conf=0.5, min_conf=0.7, log_text=False, converse=True, guide=True, speaking_file="",
                         filter_mode="off")
b.sess, b.awake, b.extra, b.turn, b.last_city = Session(max_turns=6), False, X, 0, None
b.conv, b.t_sorry, b.system = True, -1e9, "x"
b.fast, b.cur_tm, b.fixed, b.cue_i, b.prewarm_conn = False, None, {}, 0, None
said, asked = [], []
b.say = lambda text, prio="chat", max_age=20.0, private=False: said.append(text)
b.stop_chat = lambda: None
b.state = lambda: dict(st, t_mono=__import__("time").monotonic())
b.converse = lambda text: asked.append(text)
b.weather = lambda text: said.append("WEATHER:" + text)
import threading  # noqa: E402
for line in ("do you see a chair", "hey buddy", "do you see a chair", "can you guide me", "what is in front of me",
             "what is the weather", "tell me a joke please", "bye", "can you guide me", "do you see a chair",
             "hey buddy which way should i go"):
    b.on_sentence(line, 0.9)
    for t in threading.enumerate():                  # answers prepared in a thread: wait, so the order is the spoken one
        if t is not threading.current_thread():
            t.join(2)
check("B11 a whole conversation: silent while asleep, answers while awake, silent again after 'bye', "
      "awake again on 'hey buddy'",
      len(said) == 7 and said[0] == BD.WAKE_REPLY and said[1].startswith("Yes, the camera shows what looks like a chair")
      and "move right" in said[2] and said[3].startswith("The camera shows what looks like")
      and said[4] == "WEATHER:what is the weather" and said[5] == BD.BYE_REPLY and "move right" in said[6]
      and asked == ["tell me a joke please"], (said, asked))
n = len(said)
b.on_sentence("the", 0.2)
b.on_sentence("uh what was that thing about", 0.3)
# 25 Nov evening (owner: "never stay silent"): expectation changed. Before: a stray word was ignored silently and the
# apology was "Sorry, I didn't catch that."  Now: anything not understood gets the apology below (once in 4 s).
check("B12 awake: what is not understood is never silent - one 'Sorry, I didn't catch that. Can you repeat?', "
      "and it never reaches the model",
      said[n:] == [BD.SORRY] and BD.SORRY == "Sorry, I didn't catch that. Can you repeat?"
      and asked == ["tell me a joke please"], said[n:])
n, k = len(said), len(asked)
OFF = ["introduce yourself", "what is safe step", "is it safe to cross the road", "can you explain it",
       "what is the status of my order", "how do i make tea", "say that again", "what is my name"]
for line in OFF:
    b.on_sentence(line, 0.9)
check("B12b conversation mode: off-script questions all go to the model - no fixed answer, no safety-word reply",
      asked[k:] == OFF and said[n:] == [], (asked[k:], said[n:]))
ext = ("weather", "find", "guide")
fu = [R.classify(q_, "weather", 10.0, ext) for q_ in
      ("but what about tomorrow", "what about tomorrow", "and tomorrow", "okay so how about tonight",
       "what about tomorrow in delhi", "but what about the rain", "in mumbai", "tomorrow please")]
check("B12d (26 Nov device run) weather follow-ups with a filler word in front reuse the weather tool; an ordinary "
      "sentence with 'tonight' in it does not, and nothing is a follow-up without a weather answer before it",
      fu == ["weather"] * len(fu)
      and R.classify("i want to cook dinner tonight", "weather", 10.0, ext) == "chat"
      and R.classify("but what about tomorrow", "chat", 10.0, ext) == "chat"
      and R.classify("but what about tomorrow", "weather", 500.0, ext) == "chat", fu)
check("B12e (26 Nov) while a warning or a cue plays the user's words are kept; while Buddy's answer plays they "
      "are not; the warning's own echo alone is still nothing",
      BD.keepable("Obstacle on your right. Please pause.", 2) and BD.keepable("Warning, obstacle ahead.", 3)
      and BD.keepable("Buddy, One moment.", 0) and BD.keepable("Buddy, Yes, I'm listening.", 1)
      and not BD.keepable("Buddy, The capital of Japan is Tokyo.", 0) and not BD.keepable("", None)
      and BD.strip_echo("can you help me obstacle on your right please pause make a cup of tea",
                        "Obstacle on your right. Please pause.") == "can you help me make a cup of tea"
      and BD.strip_echo("obstacle on your right please pause", "Obstacle on your right. Please pause.") == "")
import time as _t                                    # noqa: E402
m0, mk = len(asked), b.turn
b.last_ask = None                                    # the test sentences above were "said" a moment ago
b.on_sentence("can you help me make a cup of", 0.9, {"t_end": _t.monotonic()})
b.on_sentence("tea", 0.9, {"t_end": _t.monotonic()})
joined = asked[m0:]
b.last_ask = (b.last_ask[0] - 10.0, b.last_ask[1], b.last_ask[2])        # ... and ten seconds later
b.on_sentence("how long does that take", 0.9, {"t_end": _t.monotonic()})
check("B12f (26 Nov) a sentence that goes on right after the question is joined to it and asked whole; a "
      "question ten seconds later is a new one",
      joined[-1:] == ["can you help me make a cup of tea"] and asked[-1] == "how long does that take", asked[m0:])
check("B12c a warning's own words are removed from what the open microphone heard",
      BD.strip_echo("obstacle on your left please pause", "Obstacle on your left. Please pause.") == ""
      and BD.strip_echo("what is the capital obstacle on your left please pause of france",
                        "Obstacle on your left. Please pause.") == "what is the capital of france"
      and BD.strip_echo("tell me about the moon landing", "Obstacle ahead. Please pause.")
      == "tell me about the moon landing")

# weather (no internet in this test: the fetch function is a stand-in)
REPLY = {"current": {"temperature_2m": 29.4, "weather_code": 2},
         "daily": {"weather_code": [2, 61], "temperature_2m_max": [31.2, 30.0], "temperature_2m_min": [24.6, 24.0],
                   "precipitation_probability_max": [40, 70]}}


def fake_get(url, params, timeout):
    if "geocoding" in url:
        return {"results": [{"name": params["name"].title(), "latitude": 1.0, "longitude": 2.0}]} \
            if params["name"] != "nowhereville" else {}
    return REPLY


def no_net(url, params, timeout):
    raise OSError("network unreachable")


W._geo_cache.clear()
w1 = W.answer("what is the weather in testtown", get=fake_get, config="/nonexistent")
w2 = W.answer("and tomorrow", last_city="testtown", get=fake_get, config="/nonexistent")
check("B13 weather wording, today and tomorrow, for the city in the question and for the follow-up",
      w1 == ("In Testtown it is 29 degrees and partly cloudy. Today: a high of 31 and a low of 25 degrees, "
             "40 percent chance of rain.", "testtown")
      and w2[0] == "Tomorrow in Testtown: light rain, a high of 30 and a low of 24 degrees, 70 percent chance of rain.",
      (w1, w2))
check("B14 no internet, no city, unknown place: each is said plainly and nothing raises",
      W.answer("weather in othertown", get=no_net, config="/nonexistent")[0] == W.NO_NET
      and W.answer("what is the weather", get=fake_get, config="/nonexistent") == (W.NO_CITY, None)
      and "couldn't find a place called nowhereville" in W.answer("weather in nowhereville", get=fake_get,
                                                                  config="/nonexistent")[0])
check("B15 the place is taken from the question only when one is named",
      W.parse_city("what is the weather in new delhi tomorrow") == "new delhi"
      and W.parse_city("weather in chennai") == "chennai" and W.parse_city("how is the weather today") is None)
B.finish(fails)
