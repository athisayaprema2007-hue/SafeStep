#!/usr/bin/env python3
"""DIAGNOSTIC, not a test: why does a NEW identity begin in the logged live proposals? For every identity born while
another identity was live, the nearest live identity is described: how far the new piece is from that identity's
median foot point (the gate reference), from its LAST matched foot point, from where a steady movement would put it
(v9.15, if the build has it), how the depth and the outline size compare, and how long ago it was last matched.
Replays logged proposals only (no camera shift, persons or filter). No camera, GPU, player or sound.
Run:  SAFESTEP_BUILD=<build> python3 diag_births_v915.py <proposals_*.jsonl>"""
import collections
import json
import sys

import _buildroot as B

B.use()
import hazard_layer as hl  # noqa: E402

d = B.load("demo", "detect_demo.py")
W, H = 1280, 720
rows = [json.loads(l) for l in open(sys.argv[1]) if l.strip()]
rows = [r for r in rows if "in_path" in r]
h = hl.HazardShadow(W, H, corridor=d.Corridor("0.30,0.70,0.42,0.58,0.45", W, H), min_overlap=0.25, min_height_frac=0.08)
due, births = [], []
foot = lambda b: (0.5 * (b[0] + b[2]), b[3])     # noqa: E731
dist = lambda a, b: ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5   # noqa: E731
area = lambda b: max(1.0, (b[2] - b[0]) * (b[3] - b[1]))   # noqa: E731
for seq, r in enumerate(rows):
    t = r["t_cap"]
    h.set_speech(True, True, t)
    for pid, aid in due:
        h.ack(pid, "completed", aid) if aid is not None else h.ack(pid, "completed")
    due = []
    props = [dict(box=q["box"], z=q["z"], in_path=True) for q in r["in_path"]]
    before = {}
    for tr in h.tracks:
        before[tr.id] = dict(med=tr.foot_med((0, 0)), last=foot(tr.box_now((0, 0))), box=list(tr.box_now((0, 0))),
                             zmed=tr.z_med(), zlast=tr.z_now(), age=t - tr.last_t, hits=tr.hits,
                             pred=tr.moving_ref((0, 0)) if hasattr(tr, "moving_ref") else None,
                             warned=tr.warned is not None)
    for dd in h.update(t, (0, 0), (0, 0), [], None, dict(seq=seq, t_cap=t - .01, shift=(0, 0), props=props, info={}), "ok"):
        if dd.get("delivery") == "pending":
            due.append((dd["ptrack"], dd.get("attempt")))
    for tr in h.tracks:
        if tr.id in before or tr.hits != 1:
            continue
        fp = foot(tr.box)
        if not before:
            births.append(dict(t=round(t - rows[0]["t_cap"], 1), id=tr.id, cls="no other identity live"))
            continue
        k, b = min(before.items(), key=lambda kv: dist(fp, kv[1]["last"]))
        g = max(h.gate_px, h.gate_wfrac * (b["box"][2] - b["box"][0]))
        du_med, du_last = dist(fp, b["med"]), dist(fp, b["last"])
        du_pred = dist(fp, b["pred"]) if b["pred"] else None
        dz_med = abs(tr.z_now() - b["zmed"]) / max(1e-3, b["zmed"])
        dz_last = abs(tr.z_now() - b["zlast"]) / max(1e-3, b["zlast"])
        size = area(tr.box) / area(b["box"])
        if du_last > 3 * g:
            cls = "far from every live identity (> 3 gates from the nearest): a different place"
        elif b["age"] > 0.6:
            cls = "nearest identity had not been matched for > 0.6 s (its own piece was missing)"
        elif size > 2.0 or size < 0.5:
            cls = "outline size changed by more than a factor 2 against the nearest identity (merge / split / part)"
        elif du_med <= g and dz_med <= h.gate_z:
            cls = "inside both gates of the nearest identity, yet new (that identity took another piece, or person rule)"
        elif du_last <= g and dz_last <= h.gate_z:
            cls = "within the gates of the nearest identity's LAST matched point, outside its median (median lag)"
        elif du_last <= g:
            cls = "foot within the gate of the last point, depth differs by more than the depth gate"
        elif dz_last <= h.gate_z:
            cls = "depth within the gate, foot point jumped by more than the foot gate (1 to 3 gates)"
        else:
            cls = "foot AND depth both outside the gates of the last matched point"
        births.append(dict(t=round(t - rows[0]["t_cap"], 1), id=tr.id, cls=cls, near=k, gate=round(g), du_med=round(du_med),
                           du_last=round(du_last), du_pred=None if du_pred is None else round(du_pred),
                           dz_med=round(dz_med, 2), dz_last=round(dz_last, 2), size=round(size, 2),
                           age=round(b["age"], 2), near_warned=b["warned"]))
print(f"BUILD {B.ROOT}\nLOG {sys.argv[1]}\nidentities born: {h.ids['born']}; listed below (born while the log ran): {len(births)}")
c = collections.Counter(x["cls"] for x in births)
for k, v in c.most_common():
    print(f"{v:4d}  {k}")
print(f"with a steady-movement prediction available for the nearest identity: {sum(1 for x in births if x.get('du_pred') is not None)}")
print()
for x in births:
    print(json.dumps(x))
B.finish(0, "diagnostic only")
