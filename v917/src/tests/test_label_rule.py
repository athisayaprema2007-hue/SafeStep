#!/usr/bin/env python3
"""Naming rule of 2026-11-26 (owner, NOT VALIDATED): an object is named only when the detector's confidence reaches
the threshold (default 0.6, adjustable) AND its class is in the list of common classes; otherwise "Obstacle" /
"an object". An obstruction without a label of its own (depth layer, floor region) takes the detector's label of the
same place under the same rule. Every detection can be logged (--label-log).
No camera, GPU inference, microphone or sound.   Run:  SAFESTEP_BUILD=<build folder> python3 test_label_rule.py"""
import os
import subprocess
import sys

import _buildroot as B

B.use("buddy")
import detect_demo as dd          # noqa: E402
import responders as R            # noqa: E402

fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{str(info)[:600]}]"), flush=True)
    fails += 0 if cond else 1


C = {n: dd.COCO.index(n) for n in ("person", "chair", "umbrella", "cat", "laptop", "bottle", "refrigerator")}
ALLOWED = list(dd.COMMON_CLASSES)


def hist(name, conf, n=12):
    return [(C[name], conf)] * n


def said(name, conf, th=0.6, allowed=ALLOWED, per=None):
    return dd.spoken_text(hist(name, conf), C[name], th, 0.7, per or {}, 10, allowed)[0]


check("L1 a common class at or above 0.6 is named; below it is 'Obstacle'",
      said("chair", 0.61) == "Possible obstacle: chair" and said("chair", 0.59) == dd.GENERIC
      and said("person", 0.9) == "Possible obstacle: person" and said("laptop", 0.7) == "Possible obstacle: laptop",
      (said("chair", 0.61), said("chair", 0.59)))
check("L2 a rare or easily confused class is never named, whatever the confidence",
      [said(n, 0.99) for n in ("umbrella", "cat", "refrigerator")] == [dd.GENERIC] * 3
      and not {"umbrella", "cat", "dog", "refrigerator", "microwave", "oven", "suitcase"} & set(dd.COMMON_CLASSES))
check("L3 the threshold is a setting: 0.5 names a 0.55 chair, 0.8 does not name a 0.7 chair",
      said("chair", 0.55, th=0.5) == "Possible obstacle: chair" and said("chair", 0.7, th=0.8) == dd.GENERIC)
check("L4 without a class list (name_classes 'all') the old rule is unchanged",
      dd.spoken_text(hist("umbrella", 0.9), C["umbrella"], 0.6, 0.7, {}, 10)[0] == "Possible obstacle: umbrella"
      and dd.spoken_text(hist("umbrella", 0.9), C["umbrella"], 0.6, 0.7, {}, 10, None)[0] == "Possible obstacle: umbrella")

NAM = {"default_conf": 0.6, "per_class": {}, "name_classes": ALLOWED}
BOX = (400, 300, 600, 700)


def det(name, conf, box=(380, 280, 620, 710)):
    return (*box, C[name], conf)


b1 = dd.borrow_label(BOX, [det("chair", 0.72)], NAM)
check("L5 an unlabelled obstruction takes the label of the detection on the same place (confidence >= 0.6)",
      b1 is not None and b1[0] == "chair" and abs(b1[1] - 0.72) < 1e-6 and b1[2] >= 0.99, b1)
check("L6 ... not below the threshold, not a rare class, not a detection somewhere else, not from nothing",
      dd.borrow_label(BOX, [det("chair", 0.59)], NAM) is None
      and dd.borrow_label(BOX, [det("umbrella", 0.95)], NAM) is None
      and dd.borrow_label(BOX, [det("chair", 0.9, (900, 100, 1100, 400))], NAM) is None
      and dd.borrow_label(BOX, [], NAM) is None and dd.borrow_label(None, [det("chair", 0.9)], NAM) is None)
check("L7 two detections on it: the more confident allowed one; the setting moves the limit; per-class limits count",
      dd.borrow_label(BOX, [det("chair", 0.65), det("person", 0.9), det("cat", 0.99)], NAM)[0] == "person"
      and dd.borrow_label(BOX, [det("chair", 0.55)], dict(NAM, default_conf=0.5))[0] == "chair"
      and dd.borrow_label(BOX, [det("chair", 0.7)], dict(NAM, per_class={"chair": 0.8})) is None)
check("L8 the warning wording for a borrowed label is the usual one",
      dd.guidance_text("Possible obstacle: chair", "left") == "Possible chair on your left. Please pause.")
check("L9 the same place as a tracked object is not a second object",
      dd.covered_by(BOX, [(380, 280, 620, 710)]) and not dd.covered_by(BOX, [(900, 100, 1100, 400)])
      and not dd.covered_by(BOX, []))

NOW = 1000.0
st = {"t_mono": NOW, "camera_problems": [], "degraded": [], "sensors": {"link": "ok", "zones": {}},
      "objects": [{"name": "chair", "label_raw": "chair", "pos": "ahead", "in_path": True, "cx": 0.5},
                  {"name": None, "label_raw": "chair", "pos": "left", "in_path": False, "cx": 0.1},
                  {"name": None, "label_raw": "umbrella", "pos": "right", "in_path": False, "cx": 0.9}]}
ans = R.scene_description(st, NOW, demo=True)
check("L10 Buddy's scene answer uses the same rule: only what the rule named is named, the rest is 'an object'",
      ans == "There is a chair ahead. There is also an object to your left. There is also an object to your right.",
      ans)


def dry(*opts):
    r = subprocess.run([sys.executable, os.path.join(B.ROOT, "supervisor.py"), "--dry-run", *opts],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, timeout=60)
    return [l for l in r.stdout.splitlines() if l.startswith("COMPONENT")]


on, off = dry("--depth", "--label-log"), dry("--depth")
check("L11 the detection log is on only with --label-log, and only the detector gets the option",
      not any("--label-log" in l for l in off) and [l for l in on if "--label-log" in l] == [on[-1]]
      and [l.replace(" --label-log", "") for l in on] == off, on)
src = open(os.path.join(B.ROOT, "detect_demo.py")).read()
check("L12 the detection log writes every detection with label, confidence and whether the rule would name it",
      '"det": COCO[c_], "conf": round(float(cf_), 3)' in src and '"named":' in src)
B.finish(fails)
