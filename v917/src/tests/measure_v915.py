#!/usr/bin/env python3
"""MEASUREMENT, not a regression test (always exits 0 unless it cannot run). The depth-layer proposals LOGGED in the
live rounds (15 and 22 November, including both sessions of the 22nd evening) are fed, map by map, through the build's
hazard layer with the real route outline, and identities / decisions are counted per round, so that two builds can
be compared on REAL logged proposals and not only on synthetic sequences.
LIMITS: it replays what the depth layer proposed, not camera images; camera shift, detected persons and the existing
warning filter are NOT in the replay; every spoken decision is reported "completed" at once. The counts are those of
the hazard layer alone and differ from what was heard live. A lower count is NOT by itself an improvement: whether a
first warning of a real object was lost cannot be read from these numbers. No camera, GPU, player or sound.
Run:  SAFESTEP_BUILD=<build folder> python3 measure_v915.py"""
import glob
import json
import os

import _buildroot as B

B.use()
import hazard_layer as hl  # noqa: E402

d = B.load("demo", "detect_demo.py")
W, H = 1280, 720
LOGS = []
for folder in ("live_logs_20261115", "live_logs_20261122", "live_logs_20261122_v913"):
    LOGS += sorted(glob.glob(os.path.expanduser(f"~/safestep/checks/{folder}/proposals_*.jsonl")))
LOGS += sorted(glob.glob(os.path.expanduser("~/safestep/checks/live_logs_20261122_v914/*/proposals_*.jsonl")))


def replay(path):
    rows = [json.loads(l) for l in open(path) if l.strip()]
    rows = [r for r in rows if "in_path" in r]
    if len(rows) < 2:
        return None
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
            dec.append(dd["kind"])
            if dd.get("delivery") == "pending":
                due.append((dd["ptrack"], dd.get("attempt")))
    return rows, h, dec


print(f"BUILD {B.ROOT}")
print("round (folder/start)                       s   maps | decisions: new urgent | identities born died | pieces: assigned part-of fragment")
tot = {"dec": 0, "urg": 0, "born": 0, "died": 0, "s": 0.0}
for p in LOGS:
    r = replay(p)
    if r is None:
        continue
    rows, h, dec = r
    dur = rows[-1]["t_cap"] - rows[0]["t_cap"]
    nu = sum(1 for x in dec if x == "urgent")
    name = os.path.basename(os.path.dirname(p))[10:] + "/" + os.path.basename(p)[10:-6]
    print(f"{name:40s} {dur:5.0f} {len(rows):5d} | {len(dec) - nu:10d} {nu:6d} | {h.ids['born']:15d} {h.ids['died']:4d} | "
          f"{h.ids['assigned']:16d} {h.ids['part_of']:7d} {h.ids.get('fragment', 0):8d}")
    tot["dec"] += len(dec) - nu
    tot["urg"] += nu
    tot["born"] += h.ids["born"]
    tot["died"] += h.ids["died"]
    tot["s"] += dur
print(f"ALL ROUNDS ({tot['s'] / 60:.1f} min): first-warning decisions {tot['dec']}, urgent {tot['urg']}, identities born "
      f"{tot['born']}, died {tot['died']}")
B.finish(0, "measurement only")
