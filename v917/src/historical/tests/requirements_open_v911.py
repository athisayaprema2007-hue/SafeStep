#!/usr/bin/env python3
"""OPEN REQUIREMENTS, measured. This file is NOT a regression test: it checks agreed requirements that the build does
NOT yet meet, so that they stay visible with a number. It exits 1 while any of them is unmet. It is not named test_*.py
on purpose: the regression runner must show what still works, this file shows what is still missing.
Input: the proposals logged in the live rounds of 2026-11-15, fed through the build's hazard layer with the real
corridor (as in test_v911.py, group L). No camera, GPU inference, player or sound.
Run:  SAFESTEP_BUILD=<build folder> python3 requirements_open_v911.py"""
import glob
import json
import os
import sys

import _buildroot as B

B.use()
import hazard_layer as hl  # noqa: E402

d = B.load("demo", "detect_demo.py")
W, H = 1280, 720
# copies of the proposals logs the live rounds wrote (text only), kept outside every build folder
LIVE = sorted(glob.glob(os.path.expanduser("~/safestep/checks/live_logs_20261115/proposals_20261115-*.jsonl")))
STILL = ("20261115-184723", "20261115-185040", "20261115-185817", "20261115-190211", "20261115-201312",
         "20261115-201551", "20261115-203329", "20261115-213900", "20261115-225713")     # nothing was moved in these
unmet = 0


def req(name, met, info):
    global unmet
    print(("MET   " if met else "UNMET ") + name + f"   [{str(info)[:420]}]", flush=True)
    unmet += 0 if met else 1


def bearing(b):
    cx = 0.5 * (b[0] + b[2])
    return "left" if cx < 540 else ("right" if cx > 700 else "ahead")


if not LIVE:
    print("the proposals logs of the live rounds are not on this machine: nothing measured")
    B.finish(1, "NOT MEASURED")
rows = []
for p in LIVE:
    tag = os.path.basename(p)[10:-6]
    if tag not in STILL:
        continue
    maps = [json.loads(l) for l in open(p) if l.strip()]
    h = hl.HazardShadow(W, H, corridor=d.Corridor("0.30,0.70,0.42,0.58,0.45", W, H), min_overlap=0.25, min_height_frac=0.08)
    dec, due = [], []
    for seq, r in enumerate(maps):
        t = r["t_cap"]
        h.set_speech(True, True, t)
        for pid, aid in due:
            h.ack(pid, "completed", aid) if aid is not None else h.ack(pid, "completed")
        due = []
        props = [dict(box=q["box"], z=q["z"], in_path=True) for q in r["in_path"]]
        for dd in h.update(t, (0, 0), (0, 0), [], None, dict(seq=seq, t_cap=t - .01, shift=(0, 0), props=props, info={}), "ok"):
            dec.append(bearing(dd["box"]))
            if dd.get("delivery") == "pending":
                due.append((dd["ptrack"], dd.get("attempt")))
    dur = maps[-1]["t_cap"] - maps[0]["t_cap"]
    ahead = sum(1 for r in maps if any(bearing(q["box"]) == "ahead" for q in r["in_path"]))
    rows.append(dict(round=tag, s=round(dur), left=dec.count("left"), ahead=dec.count("ahead"), died=h.ids["died"],
                     ahead_seen=round(100 * ahead / len(maps))))

minutes = sum(r["s"] for r in rows) / 60.0
req("R-MISS the object on the left (proposed on every depth map) is warned in EVERY still-scene round",
    all(r["left"] >= 1 for r in rows), [(r["round"], r["left"]) for r in rows])
req("R-REPEAT no object of a still scene is warned more than once in a round",
    all(r["left"] <= 1 and r["ahead"] <= 1 for r in rows), [(r["round"], r["left"], r["ahead"]) for r in rows])
req("R-STABLE identities of still objects do not die (at most 1 death per minute of still scene)",
    sum(r["died"] for r in rows) <= minutes, f"{sum(r['died'] for r in rows)} deaths in {minutes:.1f} min: "
    + str([(r["round"], r["died"]) for r in rows]))
req("R-PROPOSAL the small object ahead is proposed on at least 90 % of the depth maps in every still-scene round "
    "(this is the depth layer itself, before any tracking)", all(r["ahead_seen"] >= 90 for r in rows),
    [(r["round"], f"{r['ahead_seen']} %") for r in rows])
print(f"{unmet} OPEN REQUIREMENT(S) UNMET" if unmet else "ALL MEASURED REQUIREMENTS MET")
B.finish(unmet, f"{unmet} open requirement(s) unmet" if unmet else "all measured requirements met")
