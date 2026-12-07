#!/usr/bin/env python3
"""Slope ratio of in-path proposals per scene, split by what they are (hand boxes / known fixed structures).
Reads trace/prop_<tag>/proposals.jsonl written by prop_eval.py."""
import json
import os
import sys

import numpy as np

T = os.path.expanduser("~/safestep/dev_v79/trace")
# known things, frame-pixel boxes (hand-marked from the overlays): name -> list of (tag, box)
KNOWN = {
    "bag": [("A_2206", (578, 348, 697, 472)), ("B_2203", (592, 440, 710, 570))],
    "stool": [("A_2206", (565, 224, 700, 350)), ("B_2203", (577, 318, 708, 437))],
    "dressing table": [(t, (420, 80, 790, 410)) for t in ("C1_clear", "C2_clear", "C3_clear", "P1_pillow")],
    "pillow": [("P1_pillow", (270, 440, 935, 720))],
    "drawers/bed edge (beside strip)": [(t, b) for t in ("A_2206", "B_2203") for b in ((360, 260, 540, 720),
                                                                                     (735, 330, 905, 720))],
}


def cont(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return ix * iy / max(1, (a[2] - a[0]) * (a[3] - a[1]))


res = {}
for tag in sys.argv[1:]:
    for line in open(f"{T}/prop_{tag}/proposals.jsonl"):
        r = json.loads(line)
        for p in r["in_path"]:
            name = "UNEXPLAINED"
            for k, lst in KNOWN.items():
                if any(t == tag and cont(p["box"], b) >= 0.6 for t, b in lst):
                    name = k
                    break
            res.setdefault(name, []).append((tag, r["i"], p["slope"], p["h_max"], p["z"], p["box"]))
for k, v in res.items():
    s = np.array([x[2] for x in v])
    print(f"{k:34s} n={len(v):4d} slope p5 {np.percentile(s, 5):.2f} median {np.median(s):.2f} p95 {np.percentile(s, 95):.2f}"
          f" max {s.max():.2f}")
print("\nUNEXPLAINED examples:")
for x in sorted(res.get("UNEXPLAINED", []), key=lambda x: -x[2])[:12]:
    print("  ", x)
