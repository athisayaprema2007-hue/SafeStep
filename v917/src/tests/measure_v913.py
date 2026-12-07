#!/usr/bin/env python3
"""MEASUREMENT, not a regression test (it is not named test_*.py and always exits 0 unless it cannot run).
The depth-layer proposals LOGGED in the live rounds of 2026-11-15 and 2026-11-22 are fed, map by map, through the
build's hazard layer with the real route outline. It prints, for one build, misses / repeats / urgency / stability
side by side, so that two builds can be compared and unmet requirements stay visible with numbers.
LIMITS: it replays what the depth layer proposed, not camera images. The existing warning filter (named objects,
floor regions, the person) is NOT in the replay, so the counts are those of the hazard layer alone and differ from
what was heard live. No camera, GPU inference, player or sound.
Run:  SAFESTEP_BUILD=<build folder> python3 measure_v913.py"""
import glob
import json
import os

import _buildroot as B

B.use()
import hazard_layer as hl  # noqa: E402

d = B.load("demo", "detect_demo.py")
W, H = 1280, 720
LOGS = sorted(glob.glob(os.path.expanduser("~/safestep/checks/live_logs_2026111[5]/proposals_*.jsonl"))
              + glob.glob(os.path.expanduser("~/safestep/checks/live_logs_20261122/proposals_*.jsonl")))
# what each round was (from the session notes); scene = where the camera stood
ROUNDS = {
    "20261115-184723": ("still", "evening 15th"), "20261115-185040": ("still", "evening 15th"),
    "20261115-185817": ("still", "evening 15th"), "20261115-190211": ("still", "evening 15th"),
    "20261115-201312": ("still", "evening 15th"), "20261115-201551": ("still", "evening 15th"),
    "20261115-203329": ("still", "evening 15th"), "20261115-213900": ("still", "evening 15th"),
    "20261115-225713": ("still", "evening 15th"), "20261115-203046": ("moving", "evening 15th"),
    "20261122-183321": ("still", "22nd"), "20261122-182836": ("moved after 17 s", "22nd"),
    "20261122-191134": ("moving", "22nd"),
}


def bearing(b):
    cx = 0.5 * (b[0] + b[2])
    return "left" if cx < 540 else ("right" if cx > 700 else "ahead")


def replay(path):
    rows = [json.loads(l) for l in open(path) if l.strip()]
    rows = [r for r in rows if "in_path" in r]
    h = hl.HazardShadow(W, H, corridor=d.Corridor("0.30,0.70,0.42,0.58,0.45", W, H), min_overlap=0.25, min_height_frac=0.08)
    dec, due = [], []
    for seq, r in enumerate(rows):
        t = r["t_cap"]
        h.set_speech(True, True, t)
        for pid, aid in due:
            h.ack(pid, "completed", aid) if aid is not None else h.ack(pid, "completed")
        due = []
        props = [dict(box=q["box"], z=q["z"], in_path=True) for q in r["in_path"]]
        for dd in h.update(t, (0, 0), (0, 0), [], None, dict(seq=seq, t_cap=t - .01, shift=(0, 0), props=props, info={}), "ok"):
            dec.append((dd["kind"], bearing(dd["box"]), dd["ptrack"], round(t - rows[0]["t_cap"], 1), dd["reason"][:40]))
            if dd.get("delivery") == "pending":
                due.append((dd["ptrack"], dd.get("attempt")))
    return rows, h, dec


print(f"BUILD {B.ROOT}")
print("round            kind              s   maps | decisions: all new urgent | left ahead right | identities born died fragment")
tot = {"still_s": 0.0, "still_died": 0, "still_repeat_rounds": 0, "still_rounds": 0, "edge_left": [], "edge_right": [],
       "move_dec": 0, "move_urgent": 0, "move_s": 0.0}
for p in LOGS:
    tag = os.path.basename(p)[10:-6]
    if tag not in ROUNDS:
        continue
    kind, scene = ROUNDS[tag]
    rows, h, dec = replay(p)
    dur = rows[-1]["t_cap"] - rows[0]["t_cap"]
    by = {b: sum(1 for x in dec if x[1] == b) for b in ("left", "ahead", "right")}
    nu = sum(1 for x in dec if x[0] == "urgent")
    print(f"{tag}  {kind:16s} {dur:4.0f} {len(rows):5d} | {len(dec):3d} {len(dec) - nu:3d} {nu:3d}            | "
          f"{by['left']:3d} {by['ahead']:4d} {by['right']:4d}  | {h.ids['born']:4d} {h.ids['died']:4d} {h.ids.get('fragment', 0):4d}")
    if kind == "still":
        tot["still_rounds"] += 1
        tot["still_s"] += dur
        tot["still_died"] += h.ids["died"]
        per_id = {}
        for x in dec:
            per_id[x[1]] = per_id.get(x[1], 0) + 1
        tot["still_repeat_rounds"] += 1 if any(v > 1 for v in per_id.values()) else 0
        tot["edge_left"].append(by["left"])
        tot["edge_right"].append(by["right"])
    elif kind == "moving":
        tot["move_dec"] += len(dec)
        tot["move_urgent"] += nu
        tot["move_s"] += dur
print()
n = tot["still_rounds"]
print(f"STILL ROUNDS ({n} rounds, {tot['still_s'] / 60:.1f} min)")
print(f"  repeats    : rounds in which one bearing was decided more than once: {tot['still_repeat_rounds']} of {n}   (requirement: 0)")
print(f"  stability  : identity deaths {tot['still_died']} = {tot['still_died'] / max(1e-9, tot['still_s'] / 60):.1f} per minute   (requirement: at most 1 per minute)")
print(f"  side furniture, hazard layer only: LEFT decided in {sum(1 for v in tot['edge_left'] if v)} of {n} rounds, "
      f"RIGHT in {sum(1 for v in tot['edge_right'] if v)} of {n}   (requirement: the same way in every round of one scene)")
print(f"MOVING ROUNDS ({tot['move_s']:.0f} s): {tot['move_dec']} hazard-layer decisions, of them urgent {tot['move_urgent']}   "
      f"(no agreed number; fewer repeats without missing the handbag is the aim)")
B.finish(0, "measurement only")
