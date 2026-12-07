#!/usr/bin/env python3
"""v7.8 DEV: analyse shadow/apply replays of the depth prioritisation.
usage: analyse_prio.py CLIP SHADOW_DIR APPLY_DIR [REF_ALERTS_CSV]
- warnings identical? shadow alerts vs a v7.7 reference (time, id, label, box)
- how often a multi-candidate selection happens, how often the proposal differs, why it falls back
- ordering PROXY: for 'nearer' proposals, does depth agree with the box-base cue (base lower in the image = nearer
  for floor-standing objects)? Disagreements are drawn to CLIP/prio_review/ for a visual check. NOT ground truth.
- starvation: objects warned in shadow but never in apply (and the reverse), first-warning delay differences."""
import collections
import json
import os
import statistics as st
import sys

import cv2

clip, sh, ap_ = sys.argv[1], sys.argv[2], sys.argv[3]
ref = sys.argv[4] if len(sys.argv) > 4 else None
LAB = None
try:
    sys.path.insert(0, os.path.expanduser("~/safestep/dev_v78"))
    import importlib.util
    spec = importlib.util.spec_from_file_location("d", os.path.expanduser("~/safestep/dev_v78/detect_demo.py"))
    d = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(d)
    LAB = d.LABELS
except Exception:
    pass
name = (lambda c: LAB[c]) if LAB else str


def alerts(path):
    out = []
    for line in open(path):
        f = line.rstrip("\n").split(",")
        out.append({"wall": f[0], "id": int(f[1]), "label": f[2], "box": f[3]})
    return out


A_sh, A_ap = alerts(os.path.join(sh, "alerts.csv")), alerts(os.path.join(ap_, "alerts.csv"))
print(f"== {clip}")
if ref:
    A_ref = alerts(ref)
    same = [(a["wall"], a["id"], a["label"], a["box"]) for a in A_sh] == \
           [(a["wall"], a["id"], a["label"], a["box"]) for a in A_ref]
    print(f"warnings: shadow {len(A_sh)} vs v7.7 reference {len(A_ref)}: {'IDENTICAL' if same else 'DIFFERENT'}")
    if not same:
        for x, y in zip(A_sh, A_ref):
            if (x["wall"], x["id"], x["box"]) != (y["wall"], y["id"], y["box"]):
                print("  first difference:", x, "vs", y)
                break

P = [json.loads(x) for x in open(os.path.join(sh, "prio.jsonl"))]
P = [p for p in P if "cands" in p]
n = len(P)
diff = [p for p in P if p["differs"]]
why = collections.Counter()
for p in P:
    r = p["reason"]
    why["unknown depth" if r.startswith("unknown") else r.split(":")[0].split(" (")[0] if "within band" in r
        else ("nearer" if "nearer by" in r else r)] += 1
unk = collections.Counter(c["why"] for p in P for c in p["cands"] if c["z1"] is None)
ages = [c["age"] for p in P for c in p["cands"] if c["age"] is not None]
print(f"selections with >= 2 candidates: {n}; proposal differs: {len(diff)}")
print("  outcome: " + ", ".join(f"{k} {v}" for k, v in why.most_common()))
print("  per-candidate unknown reasons: " + (", ".join(f"{k} {v}" for k, v in unk.most_common()) or "none"))
if ages:
    print(f"  depth age at decision: median {st.median(ages):.2f} s, max {max(ages):.2f} s (limit 0.6)")

# ordering proxy
frames = {}
for line in open(os.path.join(clip, "frames.txt")):
    if line.startswith("#") or line.startswith("DROPPED"):
        continue
    nm, mono, wall = line.split()
    frames.setdefault(wall[:8], nm)
os.makedirs(os.path.join(clip, "prio_review"), exist_ok=True)
agree = disagree = 0
for p in diff:
    c = {x["id"]: x for x in p["cands"]}
    e, q = c[p["existing"]], c[p["proposed"]]
    ok = q["base"] >= e["base"]                       # proposed (depth-nearer) also has the lower base
    agree += ok
    disagree += not ok
    tag = "agree" if ok else "DISAGREE"
    print(f"  {p['wall']} existing #{e['id']} {name(e['cls'])} z1 {e['z1']} base {e['base']} cov {e['cov']} -> "
          f"proposed #{q['id']} {name(q['cls'])} z1 {q['z1']} base {q['base']} cov {q['cov']}  [{tag} with base cue]")
    fn = frames.get(p["wall"][:8])
    if fn:
        img = cv2.imread(os.path.join(clip, fn))
        for x, col in ((e, (0, 165, 255)), (q, (0, 255, 0))):
            b = x["box"]
            cv2.rectangle(img, (b[0], b[1]), (b[2], b[3]), col, 3)
            cv2.putText(img, f"#{x['id']} {name(x['cls'])} z1 {x['z1']}", (b[0], max(20, b[1] - 8)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.8, col, 2)
        cv2.putText(img, f"{p['wall']} orange=existing green=proposed ({tag})", (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
        cv2.imwrite(os.path.join(clip, "prio_review", f"{p['wall'].replace(':', '')}_{tag}.jpg"), img)
print(f"ordering proxy (depth-nearer also lower base): agree {agree}, disagree {disagree}")

# starvation / delay: shadow (existing rule) vs apply (proposal used), replay only
first_sh, first_ap = {}, {}
for a in A_sh:
    first_sh.setdefault(a["id"], (a["wall"], a["label"]))
for a in A_ap:
    first_ap.setdefault(a["id"], (a["wall"], a["label"]))


def secs(w):
    h, m, s = w.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


only_sh = {k: v for k, v in first_sh.items() if k not in first_ap}
only_ap = {k: v for k, v in first_ap.items() if k not in first_sh}
both = [(k, secs(first_ap[k][0]) - secs(first_sh[k][0]), first_sh[k][1]) for k in first_sh if k in first_ap]
later = [b for b in both if b[1] > 0.05]
earlier = [b for b in both if b[1] < -0.05]
print(f"apply vs shadow warnings: {len(A_ap)} vs {len(A_sh)}; objects warned: {len(first_ap)} vs {len(first_sh)}")
print(f"  warned in shadow but NEVER in apply (starved): {len(only_sh)} {only_sh}")
print(f"  warned only in apply: {len(only_ap)} {only_ap}")
print(f"  first warning later in apply: {len(later)} {[(k, round(dt, 2), l) for k, dt, l in later]}")
print(f"  first warning earlier in apply: {len(earlier)} {[(k, round(dt, 2), l) for k, dt, l in earlier]}")
