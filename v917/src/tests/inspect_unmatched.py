#!/usr/bin/env python3
"""For each warning present in only one version (v7.5 vs v7.6), show its repeat classification and the nearest
warnings of the other version, so each difference can be judged (missed / extra / repeat / shifted)."""
import csv
import os

os.chdir(os.path.expanduser("~/safestep/logs/v76_compare"))


def load(p):
    return list(csv.DictReader(open(p)))


def box(r):
    return [int(float(x)) for x in r["box"].strip("[]() ").replace(",", " ").split()]


def iou(a, b):
    x1, y1, x2, y2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    i = max(0, x2 - x1) * max(0, y2 - y1)
    return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i + 1e-9)


cases = {"20261111-200430": (["20:10:16.871"], ["20:10:03.356"]),
         "20261111-201317": ([], ["20:20:09.350"]),
         "20261112-112535": (["11:26:55.035", "11:27:25.167", "11:30:32.311", "11:31:19.056"],
                             ["11:26:03.163", "11:26:38.484", "11:27:08.701", "11:29:12.628", "11:31:01.498",
                              "11:31:11.800", "11:33:42.489", "11:35:55.984"])}
segs = {"A1 clear walk": ("11:27:11.584", "11:28:19.327"), "A2 toward pillow": ("11:28:19.327", "11:29:26.654"),
        "A3 turns at pillow": ("11:29:26.654", "11:31:19.699"), "A5 backpack after pillow": ("11:31:19.699", "11:33:56.486")}
for clip, (only75, only76) in cases.items():
    p75 = f"{clip}_proto_v75.csv" if os.path.exists(f"{clip}_proto_v75.csv") else f"../v75_regression/{clip}_proto_v75.csv"
    A, B = load(p75), load(f"{clip}_dev_v76.csv")
    print(f"=== {clip}")
    for tag, walls, mine, other in (("ONLY v7.5", only75, A, B), ("ONLY v7.6", only76, B, A)):
        for w in walls:
            r = next(x for x in mine if x["wall"].startswith(w[:12]))
            t = float(r["t"])
            seg = next((k for k, (s0, s1) in segs.items() if s0 <= r["wall"] < s1), "-") if clip.endswith("535") else "-"
            near = sorted(other, key=lambda x: abs(float(x["t"]) - t))[:2]
            nb = "; ".join("%s %s dt=%+.1fs IoU=%.2f" % (x["wall"][:8], x["label"], float(x["t"]) - t, iou(box(r), box(x)))
                           for x in near)
            print(f"  {tag} {r['wall'][:12]} [{seg}] {r['label']:<20} box={box(r)} {r['repeat_kind']}: "
                  f"{r['repeat_detail'][:90]}")
            print(f"        nearest in the other version: {nb}")
