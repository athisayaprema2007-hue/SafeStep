#!/usr/bin/env python3
"""Score the short identity segments (match = comparable size, IoU >= 0.3 or containment >= 0.6) (v8.0 vs v8.2): first-warning delay and repeats TOGETHER, per known object,
plus identity changes (v8.2 identity log). Ground truth = hand-checked scene windows (frames reviewed 2026-11-15).
  seg_score.py VERSION   (80 or 82)"""
import json
import os
import sys

V = sys.argv[1]
R = os.path.expanduser("~/safestep/dev_v78/recordings/20261114-184631")
F = os.path.expanduser("~/safestep/recordings/20261113-164547")
# segment -> (folder, [(object, scene window start (visible from), window end, box in that scene)])
GT = {
    "S1 bag-delay": (f"{R}/seg_v{V}_S1", [
        ("stool, scene 1", "22:02:40", "22:03:25", [574, 508, 725, 645]),
        ("bag, scene B", "22:03:37", "22:04:12", [592, 440, 710, 570]),
        ("stool, scene B", "22:03:37", "22:04:12", [577, 318, 708, 437]),
        ("bag, scene B2", "22:04:15", "22:04:50", [570, 408, 714, 565]),
        ("stool, scene B2", "22:04:15", "22:04:50", [579, 249, 710, 360])]),
    "S2 flicker": (f"{R}/seg_v{V}_S2", [
        ("stool+door (static camera)", "22:05:00", "22:05:22", [483, 300, 850, 570])]),
    "S3 re-aim": (f"{R}/seg_v{V}_S3", [
        ("stool, pre-re-aim", "22:05:22", "22:05:29", [556, 496, 700, 620]),
        ("bag, pre-re-aim", "22:05:22", "22:05:29", [576, 660, 700, 719]),
        ("bag, final scene", "22:05:45", "22:06:15", [582, 383, 693, 478]),
        ("stool, final scene", "22:05:45", "22:06:15", [570, 229, 699, 334])]),
    "S4 clear floor": (f"{F}/seg_v{V}_S4", [
        ("dressing table (end of walkway)", "16:47:52", "16:48:20", [466, 80, 819, 505])]),
}


def ts(w):
    h, m, s = w.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def match(b, g):
    ix = max(0, min(b[2], g[2]) - max(b[0], g[0]))
    iy = max(0, min(b[3], g[3]) - max(b[1], g[1]))
    i = ix * iy
    ab = max(1, (b[2] - b[0]) * (b[3] - b[1]))
    ag = max(1, (g[2] - g[0]) * (g[3] - g[1]))
    # comparable size required (a person crossing the frame or a merged region is not "the bag")
    if max(ab, ag) / min(ab, ag) > 3.0:
        return False
    return i / (ab + ag - i) >= 0.3 or max(i / ab, i / ag) >= 0.6


print(f"########## v{V}")
for seg, (folder, objs) in GT.items():
    if not os.path.isdir(folder):
        print(seg, "missing", folder)
        continue
    dec = [json.loads(x) for x in open(f"{folder}/hazard.jsonl") if '"kind": "new"' in x or '"kind": "urgent"' in x]
    base = []
    for line in open(f"{folder}/alerts.csv"):
        f = line.strip().split(",")
        base.append((f[0], f[2], [int(v) for v in f[3].strip("()").split(";")]))
    used = set()
    print(f"\n== {seg}: shadow decisions {len(dec)}, baseline warnings {len(base)}")
    for name, w0, w1, g in objs:
        t0, t1 = ts(w0), ts(w1)
        sh = [d for d in dec if t0 - 0.5 <= ts(d["wall"]) <= t1 and match(d["box"], g)]
        bl = [b for b in base if t0 - 0.5 <= ts(b[0]) <= t1 and match(b[2], g)]
        for d in sh:
            used.add(id(d))
        first_sh = ts(sh[0]["wall"]) - t0 if sh else None
        first_bl = ts(bl[0][0]) - t0 if bl else None
        firsts = [x for x in (first_sh, first_bl) if x is not None]
        print(f"  {name:32s} first warning after it is visible: shadow "
              f"{'%.1f s (%s)' % (first_sh, sh[0]['kind']) if sh else 'NONE'}, baseline "
              f"{'%.1f s' % first_bl if bl else 'none'}, combined {'%.1f s' % min(firsts) if firsts else 'NONE'}"
              f" | shadow repeats in window {max(0, len(sh) - 1)}")
    other = [d for d in dec if id(d) not in used]
    for d in other:
        print(f"  other: {d['wall']} {d['kind']} P{d['ptrack']} z{d['z']} box {d['box']} - {d['reason'][:50]}")
    idp = f"{folder}/identity.jsonl"
    if os.path.exists(idp):
        rows = [json.loads(x) for x in open(idp)]
        ev = {}
        for r in rows:
            if "event" in r:
                ev[r["event"]] = ev.get(r["event"], 0) + 1
            for a in r.get("assign", []):
                k = a["why"].split(" (")[0].split(":")[0]
                ev[k] = ev.get(k, 0) + 1
        print(f"  identity log: {ev}")
        for name, w0, w1, g in objs:
            t0, t1 = ts(w0), ts(w1)
            ids, births = set(), []
            for r in rows:
                if not (t0 <= ts(r["wall"]) <= t1):
                    continue
                for a in r.get("assign", []):
                    if match(a["piece"], g):
                        to = a["to"]
                        if isinstance(to, int):
                            ids.add(to)
                        elif isinstance(to, str) and to.startswith("NEW"):
                            ids.add(int(to.split("T")[1]))
                            births.append((r["wall"], a.get("nearest_live"), a.get("dead_not_matched")))
            print(f"    {name:32s} identities seen {sorted(ids)} | births {len(births)}"
                  + (f": first {births[0][0]} nearest live {births[0][1]} dead {births[0][2]}" if births else ""))

# ---- physical-object view (consistent with the filter's re-identification policy: the SAME object seen again after
#      a camera move is not re-announced). Per object: first warning after its FIRST appearance in the segment, and
#      every later decision about it (any scene) = a repeat.
print("\n== physical objects (first appearance -> first warning; later decisions = repeats)")
for seg, (folder, objs) in GT.items():
    if not os.path.isdir(folder):
        continue
    dec = [json.loads(x) for x in open(f"{folder}/hazard.jsonl") if '"kind": "new"' in x or '"kind": "urgent"' in x]
    names = {}
    for name, w0, w1, g in objs:
        key = name.split(",")[0]
        names.setdefault(key, []).append((ts(w0), ts(w1), g))
    for key, wins in names.items():
        t_first = min(w[0] for w in wins)
        hits = [d for d in dec if any(w0 - 0.5 <= ts(d["wall"]) <= w1 and match(d["box"], g) for w0, w1, g in wins)]
        hits.sort(key=lambda d: ts(d["wall"]))
        first = (ts(hits[0]["wall"]) - t_first) if hits else None
        print(f"  {seg:16s} {key:30s} first warning {('%.1f s (%s)' % (first, hits[0]['kind'])) if hits else 'NONE'}"
              f" | repeats {max(0, len(hits) - 1)}")
