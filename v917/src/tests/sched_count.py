#!/usr/bin/env python3
"""How often are 2+ hazards in the path at once (ongoing), versus 2+ NEW candidates on the same frame (the only
case the v7.8 scheduler ranks)? Reads a decisions.jsonl. Counts frames and distinct episodes (>= 1 s apart)."""
import collections
import json
import sys

rows = 0
n_in2 = n_alerted2 = n_cand2 = n_cand_or_wait2 = 0
episodes = []                 # (start wall, end wall, max simultaneous in-path, labels)
cur = None
labels_pairs = collections.Counter()
for line in open(sys.argv[1]):
    r = json.loads(line)
    rows += 1
    inp = [t for t in r["tracks"] if t["in"]]
    al = [t for t in inp if t["alerted"]]
    cands = [t for t in inp if t["decision"] == "candidate"]
    waiting = [t for t in inp if t["decision"].startswith("waiting for the")]
    n_in2 += len(inp) >= 2
    n_alerted2 += len(al) >= 2
    n_cand2 += len(cands) >= 2
    n_cand_or_wait2 += len(cands) + len(waiting) >= 2
    if len(inp) >= 2:
        labs = tuple(sorted(t["label"] for t in inp))
        if cur is None or r["t"] - cur[1] > 1.0:
            if cur:
                episodes.append(cur)
            cur = [r["t"], r["t"], len(inp), r["wall"], collections.Counter()]
        cur[1] = r["t"]
        cur[2] = max(cur[2], len(inp))
        cur[4][labs] += 1
if cur:
    episodes.append(cur)
long_eps = [e for e in episodes if e[1] - e[0] >= 2.0]
print(f"{sys.argv[1]}: {rows} frames")
print(f"  frames with >= 2 tracks IN PATH at once:            {n_in2} ({n_in2 / rows:.1%})")
print(f"  frames with >= 2 ALREADY-WARNED tracks in path:     {n_alerted2} ({n_alerted2 / rows:.1%})")
print(f"  frames with >= 2 NEW candidates (ranked by v7.8):   {n_cand2}")
print(f"  frames with >= 2 candidates incl. waiting in gap:   {n_cand_or_wait2}")
print(f"  episodes of >= 2 in-path tracks: {len(episodes)}, lasting >= 2 s: {len(long_eps)}, "
      f"total {sum(e[1] - e[0] for e in episodes) / 60:.1f} min")
for e in sorted(long_eps, key=lambda e: -(e[1] - e[0]))[:6]:
    print(f"    {e[3]}  {e[1] - e[0]:6.1f} s  max {e[2]} at once  e.g. {e[4].most_common(1)[0][0]}")
