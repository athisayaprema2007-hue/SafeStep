#!/usr/bin/env python3
"""Consistency (NOT accuracy): during an approach, an in-path object's box base moves DOWN the image as it gets
nearer, so its depth estimate should FALL. Rank correlation between shown estimate and box base y per track
(strongly negative = consistent). usage: approach_check.py estimates.jsonl"""
import collections
import json
import sys

rows = [json.loads(line) for line in open(sys.argv[1])]
by = collections.defaultdict(list)
for r in rows:
    if r["z_shown"] is not None:
        by[(r["id"], r["label"])].append((r["t"], r["z_shown"], r["box"][3], r["in"]))


def rank(v):
    order = sorted(range(len(v)), key=lambda i: v[i])
    r = [0] * len(v)
    for k, i in enumerate(order):
        r[i] = k
    return r


def spearman(a, b):
    ra, rb = rank(a), rank(b)
    m = (len(a) - 1) / 2
    num = sum((x - m) * (y - m) for x, y in zip(ra, rb))
    den = (sum((x - m) ** 2 for x in ra) * sum((y - m) ** 2 for y in rb)) ** 0.5
    return num / den if den else 0.0


for k, v in sorted(by.items(), key=lambda x: -len(x[1]))[:8]:
    if len(v) < 8:
        continue
    zs, ys = [x[1] for x in v], [x[2] for x in v]
    print(f"#{k[0]} {k[1]:<20} n={len(v):3} in_path={sum(x[3] for x in v) / len(v):.0%} "
          f"est {max(zs):.2f}->{min(zs):.2f} m (first {zs[0]:.2f}, last {zs[-1]:.2f}); base y {min(ys)}-{max(ys)}; "
          f"rank corr(est, base y) = {spearman(zs, ys):+.2f}")
