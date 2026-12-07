#!/usr/bin/env python3
"""Score a v8.0 shadow replay folder: baseline warnings (alerts.csv) vs shadow decisions (hazard.jsonl).
  hazard_score.py OUT_DIR [OUT_DIR ...]
Per folder: baseline warnings, shadow NEW / URGENT, shadow decisions within 3 s of a baseline warning at the same
place (duplicates), shadow repeats at the same place within 60 s, delay from first sighting to decision, and the
list of decisions with their snapshot file for manual review. Times are recording wall-clock (HH:MM:SS[.mmm])."""
import json
import os
import sys


def tsec(w):
    h, m, s = w.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    i = ix * iy
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i
    return i / u if u > 0 else 0.0


def cont(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return ix * iy / max(1, (a[2] - a[0]) * (a[3] - a[1]))


for out in sys.argv[1:]:
    alerts = []
    for line in open(os.path.join(out, "alerts.csv")):
        f = line.strip().split(",")
        box = [int(v) for v in f[3].strip("()").split(";")]
        alerts.append((tsec(f[0]), f[0], f[2], box))
    dec, cov = [], 0
    for line in open(os.path.join(out, "hazard.jsonl")):
        r = json.loads(line)
        if r.get("kind") in ("new", "urgent"):
            dec.append((tsec(r["wall"]), r))
        elif r.get("kind") == "covered_by_baseline":
            cov += 1
    snaps = sorted(f for f in os.listdir(out) if f.startswith("shadow_"))
    dup = [(t, r) for t, r in dec if any(abs(t - at) <= 3.0 and (iou(r["box"], ab) >= 0.3 or cont(r["box"], ab) >= 0.6)
                                         for at, _, _, ab in alerts)]
    rep = []
    for i, (t, r) in enumerate(dec):
        if any(t - t0 <= 60 and t > t0 and iou(r["box"], r0["box"]) >= 0.3 for t0, r0 in dec[:i]):
            rep.append((t, r))
    new = [r for _, r in dec if r["kind"] == "new"]
    urg = [r for _, r in dec if r["kind"] == "urgent"]
    ages = sorted(r["age_s"] for r in new)
    span = (alerts[-1][0] - alerts[0][0]) if len(alerts) > 1 else 0
    print(f"\n### {out}")
    print(f"baseline warnings {len(alerts)} | shadow NEW {len(new)}, URGENT {len(urg)} | baseline warnings the "
          f"proposal tracks were linked to (covered) {cov} | shadow duplicates of a baseline warning (+-3 s, same "
          f"place) {len(dup)} | shadow repeats at the same place within 60 s {len(rep)}")
    if ages:
        print(f"NEW: time from first sighting of the proposal to decision: median {ages[len(ages) // 2]:.2f} s, "
              f"max {ages[-1]:.2f} s")
    for t, r in dec:
        sn = [s for s in snaps if s.startswith(f"shadow_{r['wall'].replace(':', '')}_{r['ptrack']}")]
        flag = (" DUP" if any(r is d[1] for d in dup) else "") + (" REPEAT" if any(r is d[1] for d in rep) else "")
        print(f"  {r['wall']} {r['kind']:6s} P{r['ptrack']:<4} z{r['z']:.2f} box {r['box']} age {r['age_s']:.1f}s "
              f"link {r['link']} inside {r['inside_region']}: {r['reason'][:55]}{flag}  [{sn[0] if sn else '-'}]")
