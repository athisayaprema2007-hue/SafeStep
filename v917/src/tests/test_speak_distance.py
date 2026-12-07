#!/usr/bin/env python3
"""v9.16.2 --speak-distance (OFF by default, NOT VALIDATED): 'about N metres' added to camera obstacle warnings.
The first group (F) shows that WITHOUT the flag nothing changes: the wording function returns its input, the
supervisor builds the same demo command as the build delivered as v9.16, the pre-rendered phrase list is the
delivered one, and every use of the new code in main() sits under `if args.speak_distance`.
The second group (N) checks the wording itself: rounding to 0.5 m, 0.5-5 m, nothing beyond 5 m, nothing when the
phrase is not already rendered, nothing for urgent decisions.
No camera, GPU inference, microphone or sound.   Run:  SAFESTEP_BUILD=<build folder> python3 test_speak_distance.py"""
import os
import re
import subprocess
import sys

import _buildroot as B

B.use()
import detect_demo as dd  # noqa: E402
import voice_cache  # noqa: E402

fails = 0
REF = os.path.expanduser("~/safestep/v916_final/dev_v916")      # v9.16 exactly as delivered (never run from here)


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{str(info)[:480]}]"), flush=True)
    fails += 0 if cond else 1


TEXTS = ["Obstacle ahead. Please pause.", "Obstacle on your left. Please pause.", "Possible chair ahead. Please pause.",
         "Possible person on your right. Please pause.", "Possible step or stairs ahead. Please pause.",
         "Obstacle ahead", "Warning, Obstacle ahead. Please pause."]
ZS = [None, 0.1, 0.5, 1.0, 2.0, 2.26, 3.7, 5.0, 9.0, float("nan")]

# ---- F: flag off = unchanged ------------------------------------------------------------------------------------
bad = [(t, z) for t in TEXTS for z in ZS for k in ("new", "urgent")
       if dd.spoken_with_distance(t, z, False, 1.0, lambda c: True, k) is not t]
check("F1 flag off: the wording function returns the very same text for every text, estimate and kind", not bad, bad)

src = open(os.path.join(B.ROOT, "detect_demo.py"), encoding="utf-8").read().splitlines()
start = next(i for i, l in enumerate(src) if l.startswith("def main("))
uses = [i for i, l in enumerate(src) if i > start and re.search(r"spoken_with_distance\(|distance_phrases\(\)|"
                                                                 r"distance_scale", l)]
ungated = []
for i in uses:
    ind = len(src[i]) - len(src[i].lstrip())
    gate = [j for j in range(max(start, i - 12), i + 1)
            if src[j].strip().startswith("if args.speak_distance:") and len(src[j]) - len(src[j].lstrip()) < ind]
    if not gate and "add_argument" not in src[i] and "help=" not in src[i]:
        ungated.append((i + 1, src[i].strip()[:80]))
check("F2 flag off: every use of the new code in main() is inside `if args.speak_distance:`", uses and not ungated,
      ungated or "no use found")
check("F3 the option is a plain switch that is off unless given, and the scale defaults to 1",
      any('"--speak-distance", action="store_true"' in l for l in src)
      and any('"--distance-scale", type=float, default=1.0' in l for l in src))


def dry(root, *opts):
    r = subprocess.run([sys.executable, os.path.join(root, "supervisor.py"), "--dry-run", *opts],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, timeout=60)
    return [l.replace(root, "<BUILD>") for l in r.stdout.splitlines() if l.startswith("COMPONENT")]


for opts in (["--depth"], ["--depth", "--hazard-speak", "--sink-volume", "100"], ["--depth", "--start-muted"], []):
    mine = dry(B.ROOT, *opts)
    check(f"F4 flag off, supervisor {' '.join(opts) or '(no options)'}: no distance option reaches the demo",
          mine and not any("distance" in l for l in mine), mine)
    if os.path.isfile(os.path.join(REF, "supervisor.py")):
        ref = dry(REF, *opts)
        check(f"F5 flag off, supervisor {' '.join(opts) or '(no options)'}: component commands identical to v9.16 "
              f"as delivered", mine == ref and len(ref) >= 1, (mine, ref))
    else:
        check("F5 reference build v916_final/dev_v916 is available for the comparison", False, REF)
on = dry(B.ROOT, "--depth", "--hazard-speak", "--speak-distance", "--distance-scale", "0.8")
check("F6 flag on: the demo gets --speak-distance --distance-scale 0.8 and nothing else changes",
      [l.replace(" --speak-distance --distance-scale 0.8", "") for l in on] == dry(B.ROOT, "--depth", "--hazard-speak")
      and any(l.endswith("--hazard-speak --speak-distance --distance-scale 0.8") for l in on), on)
check("F7 flag on without --depth: nothing is added (there is no estimate to speak)",
      dry(B.ROOT, "--speak-distance") == dry(B.ROOT), dry(B.ROOT, "--speak-distance"))

base = voice_cache.phrases(dd.COCO[:80], "Warning,")
check("F8 the phrase list rendered at every start contains no distance phrase", not [p for p in base if "metre" in p],
      [p for p in base if "metre" in p][:3])
if os.path.isfile(os.path.join(REF, "voice_cache.py")):
    check("F9 voice_cache.py and hazard-independent files are byte-identical to v9.16 as delivered",
          all(B.sha(os.path.join(B.ROOT, f)) == B.sha(os.path.join(REF, f))
              for f in ("voice_cache.py", "obstacle_proposals.py", "depth_est.py", "prio_shadow.py", "buddy_link.py")))

# ---- N: the wording with the flag on ----------------------------------------------------------------------------
want = {0.2: "about half a metre", 0.6: "about half a metre", 0.8: "about 1 metre", 1.2: "about 1 metre",
        1.3: "about 1.5 metres", 2.0: "about 2 metres", 2.2: "about 2 metres", 2.3: "about 2.5 metres",
        3.7: "about 3.5 metres", 4.8: "about 5 metres", 5.0: "about 5 metres"}
got = {z: dd.distance_words(z) for z in want}
check("N1 rounded to 0.5 m, never below half a metre, up to 5 m", got == want, got)
none = [z for z in (None, 0, -1.0, 5.01, 7.5, 40.0, float("nan"), float("inf"), "x") if dd.distance_words(z) != ""]
check("N2 no estimate, nonsense, or beyond 5 m: nothing is said about distance", not none, none)
check("N3 the calibration scale is applied before rounding",
      dd.distance_words(2.6, 0.8) == "about 2 metres" and dd.distance_words(4.9, 1.2) == ""
      and dd.distance_words(6.0, 0.5) == "about 3 metres")
yes, no = (lambda c: True), (lambda c: False)
check("N4 wording: '<what> <where>, about N metres. Please pause.'",
      dd.spoken_with_distance(TEXTS[0], 2.1, True, 1.0, yes) == "Obstacle ahead, about 2 metres. Please pause."
      and dd.spoken_with_distance(TEXTS[2], 1.0, True, 1.0, yes) == "Possible chair ahead, about 1 metre. Please pause."
      and dd.spoken_with_distance(TEXTS[1], 3.4, True, 1.0, yes) == "Obstacle on your left, about 3.5 metres. Please pause.")
check("N5 a distance phrase that is not rendered yet is NOT used: the plain warning is spoken, nothing waits",
      all(dd.spoken_with_distance(t, 2.0, True, 1.0, no) is t for t in TEXTS))


def boom(c):
    raise RuntimeError("cache unavailable")


check("N6 a failing cache lookup leaves the plain warning", dd.spoken_with_distance(TEXTS[0], 2.0, True, 1.0, boom) is TEXTS[0])
check("N7 urgent hazard decisions are never lengthened",
      all(dd.spoken_with_distance(t, 2.0, True, 1.0, yes, "urgent") is t for t in TEXTS))
check("N8 a phrase without 'Please pause.' (plain wording) is left alone",
      dd.spoken_with_distance("Obstacle ahead", 2.0, True, 1.0, yes) == "Obstacle ahead")
ph = dd.distance_phrases()
made = {dd.spoken_with_distance(dd.guidance_text(s if s == "Obstacle" else "Possible obstacle: " + s[len("Possible "):]
                                                 if s.startswith("Possible ") else s, w), z, True, 1.0, yes)
        for s in dd.DIST_SUBJECTS for w in ("ahead", "left", "right") for z in dd.DIST_STEPS}
check("N9 the pre-rendered list is exactly the set of phrases the wording can produce for its subjects (90, unique)",
      len(ph) == 90 == len(set(ph)) and set(ph) == made, (len(ph), len(made), sorted(set(ph) ^ made)[:4]))
check("N10 other subjects (e.g. 'Possible dog') have no pre-rendered distance phrase, so they are spoken plain",
      not [p for p in ph if "dog" in p] and
      dd.spoken_with_distance("Possible dog ahead. Please pause.", 2.0, True, 1.0, lambda c: c in set(ph))
      == "Possible dog ahead. Please pause.")
B.finish(fails)
