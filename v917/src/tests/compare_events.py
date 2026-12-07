#!/usr/bin/env python3
"""Event-by-event comparison of two replay outputs (replay_clip.py text). For each warning:
  SAME EVENT        same place (box IoU >= 0.3) within 3 s in the other version -> timing difference
  SAME OBJECT       same place (IoU >= 0.5) warned by the other version within 30 s -> timing change, not a miss
  ONLY IN A / B     no warning for that place within 30 s in the other version -> candidate missed first warning
                    (only in A) or extra warning (only in B)
Repeats (the program's own repeat/return classification) are counted separately.
Path position (heuristic, image geometry only): IN-PATH if the box's base centre lies inside the corridor at the
base's height; NEAR if the base is in the lower quarter of the image; else FAR / BESIDE.
usage: compare_events.py A.txt B.txt [--to HH:MM:SS] [--names v7.5 v7.6b]"""
import argparse
import re

ap = argparse.ArgumentParser()
ap.add_argument("a")
ap.add_argument("b")
ap.add_argument("--to", default="99:99:99")
ap.add_argument("--from", dest="t_from", default="00:00:00")
ap.add_argument("--names", nargs=2, default=["A", "B"])
args = ap.parse_args()
W, H = 1280, 720
RX = re.compile(r"^f\d+ t=\s*([\d.]+)s (\S+) #(\d+)\s+(.+?)\s+box=\[([^\]]+)\] \"[^\"]*\" \| (\w+): (.*)$")


def load(p):
    out = []
    for line in open(p, errors="replace"):
        m = RX.match(line.strip())
        if m and args.t_from <= m.group(2)[:8] <= args.to:
            box = [int(v) for v in m.group(5).split(",")]
            out.append({"t": float(m.group(1)), "wall": m.group(2), "label": m.group(4).strip(), "box": box,
                        "kind": m.group(6), "detail": m.group(7)})
    return out


def iou(a, b):
    x1, y1, x2, y2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    i = max(0, x2 - x1) * max(0, y2 - y1)
    return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i + 1e-9)


def path(box):
    y = box[3]
    f = max(0.0, min(1.0, (y - 0.45 * H) / (0.55 * H)))
    left = (0.42 + (0.30 - 0.42) * f) * W
    right = (0.58 + (0.70 - 0.58) * f) * W
    cx = (box[0] + box[2]) / 2
    where = "IN-PATH" if left <= cx <= right else "BESIDE"
    return f"{where}/{'NEAR' if y >= 0.75 * H else 'FAR'}"


A, B = load(args.a), load(args.b)
na, nb = args.names
used, same, same_obj, only_a = set(), [], [], []
for x in A:
    cand = [(abs(y["t"] - x["t"]), j) for j, y in enumerate(B) if j not in used and abs(y["t"] - x["t"]) <= 3.0
            and iou(x["box"], y["box"]) >= 0.3]
    if cand:
        j = min(cand)[1]
        used.add(j)
        same.append((x, B[j]))
        continue
    cand = [(abs(y["t"] - x["t"]), j) for j, y in enumerate(B) if j not in used and abs(y["t"] - x["t"]) <= 30.0
            and iou(x["box"], y["box"]) >= 0.5]
    if cand:
        j = min(cand)[1]
        used.add(j)
        same_obj.append((x, B[j]))
    else:
        only_a.append(x)
only_b = [y for j, y in enumerate(B) if j not in used]
dts = [round(b["t"] - a["t"], 2) for a, b in same]
print(f"{na}: {len(A)} warnings ({sum(1 for x in A if x['kind'] != 'new')} repeat/return); "
      f"{nb}: {len(B)} warnings ({sum(1 for x in B if x['kind'] != 'new')} repeat/return)")
print(f"  SAME EVENT {len(same)}: {nb} earlier {sum(1 for d in dts if d < -0.05)}, same {sum(1 for d in dts if abs(d) <= 0.05)}, "
      f"later {sum(1 for d in dts if d > 0.05)}" + (f"; range {min(dts):+.2f} .. {max(dts):+.2f} s" if dts else ""))
for a, b in same:
    if abs(b["t"] - a["t"]) > 0.05:
        print(f"     {a['wall'][:12]} {a['label']:<20} {nb} {b['t'] - a['t']:+.2f} s  [{path(a['box'])}]")
print(f"  SAME OBJECT, different time {len(same_obj)}:")
for a, b in same_obj:
    print(f"     {a['wall'][:12]} {a['label']:<18} ({a['kind']}) vs {b['wall'][:12]} {b['label']:<18} ({b['kind']}): "
          f"{nb} {b['t'] - a['t']:+.1f} s  [{path(a['box'])}]")
print(f"  ONLY IN {na} (candidate missed first warning in {nb}) {len(only_a)}:")
for a in only_a:
    print(f"     {a['wall'][:12]} {a['label']:<20} {a['kind']}: {a['detail'][:70]}  box={a['box']} [{path(a['box'])}]")
print(f"  ONLY IN {nb} (extra in {nb}) {len(only_b)}:")
for b in only_b:
    print(f"     {b['wall'][:12]} {b['label']:<20} {b['kind']}: {b['detail'][:70]}  box={b['box']} [{path(b['box'])}]")
