#!/usr/bin/env python3
"""Deterministic A/B scoring: physical-object first warnings + repeats on the S1 bag-delay segment, and decision counts
on the walk section (11:28:50-11:31:00, with the pillow approach). Ground truth = hand-checked boxes (seg_score.py).
  ab_score.py DIR_S1 DIR_WALK [label]"""
import json
import sys

S1_OBJS = {"stool": [("22:02:40", "22:03:25", [574, 508, 725, 645]), ("22:03:37", "22:04:12", [577, 318, 708, 437]),
                     ("22:04:15", "22:04:50", [579, 249, 710, 360])],
           "bag": [("22:03:37", "22:04:12", [592, 440, 710, 570]), ("22:04:15", "22:04:50", [570, 408, 714, 565])]}


def ts(w):
    h, m, s = w.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def match(b, g):
    ix = max(0, min(b[2], g[2]) - max(b[0], g[0]))
    iy = max(0, min(b[3], g[3]) - max(b[1], g[1]))
    i = ix * iy
    ab = max(1, (b[2] - b[0]) * (b[3] - b[1]))
    ag = max(1, (g[2] - g[0]) * (g[3] - g[1]))
    if max(ab, ag) / min(ab, ag) > 3.0:
        return False
    return i / (ab + ag - i) >= 0.3 or max(i / ab, i / ag) >= 0.6


def decisions(d):
    return [json.loads(x) for x in open(f"{d}/hazard.jsonl") if '"kind": "new"' in x or '"kind": "urgent"' in x]


s1, walk = sys.argv[1], sys.argv[2]
label = sys.argv[3] if len(sys.argv) > 3 else s1
dec = decisions(s1)
out = [f"[{label}] S1: decisions {len(dec)} (new {sum(d['kind'] == 'new' for d in dec)}, "
       f"urgent {sum(d['kind'] == 'urgent' for d in dec)})"]
for name, wins in S1_OBJS.items():
    t_first = min(ts(w[0]) for w in wins)
    hits = sorted([d for d in dec if any(ts(w0) - 0.5 <= ts(d["wall"]) <= ts(w1) and match(d["box"], g)
                                         for w0, w1, g in wins)], key=lambda d: ts(d["wall"]))
    out.append(f"   {name}: first warning {('%.1f s (%s)' % (ts(hits[0]['wall']) - t_first, hits[0]['kind'])) if hits else 'NONE'}"
               f", repeats {max(0, len(hits) - 1)}")
wd = decisions(walk)
out.append(f"   walk 11:28:50-11:31:00: decisions {len(wd)} (new {sum(d['kind'] == 'new' for d in wd)}, urgent "
           f"{sum(d['kind'] == 'urgent' for d in wd)}): " + ", ".join(f"{d['wall'][3:8]} {d['kind']}" for d in wd))
print("\n".join(out))
