#!/usr/bin/env python3
"""v7.9 DEV: trace hand-marked objects in a saved recording through every SafeStep stage (offline, silent, GPU).

For each sampled frame and each marked object box it reports, stage by stage:
  1 detector  : best YOLO detection overlapping the object at ANY confidence >= 0.05 (class, conf), and whether
                it passes the live threshold (0.40)
  2 corridor  : would a perfect box for this object count as 'in the walking corridor' (Corridor.assess)?
  3 floor seg : label mix inside the object box (floor / other / stairs / unknown) at seg resolution
  4 region    : the connected 'other' region that holds the object's pixels: its box, whether it merges with
                neighbours (bed, drawers, wall), and the EXACT floor_candidates() verdict for that region alone
  5 depth     : one-sample nearest-surface depth (model estimate, relative only)
  6 tracking  : live decision log for the same frame: tracks overlapping the object, in/out, decision
Usage: trace_scene.py REC --frames A:B:STEP --obj name=x1,y1,x2,y2 [--obj ...] --tag NAME"""
import argparse
import collections
import importlib.util
import json
import os
import sys

import cv2
import numpy as np

ap = argparse.ArgumentParser()
ap.add_argument("rec")
ap.add_argument("--frames", required=True)
ap.add_argument("--obj", action="append", required=True)
ap.add_argument("--tag", required=True)
ap.add_argument("--module", default=os.path.expanduser("~/safestep/dev_v79/detect_demo.py"))
args = ap.parse_args()

sys.path.insert(0, os.path.dirname(args.module))
sys.path.insert(0, os.path.expanduser("~/safestep/floor"))
spec = importlib.util.spec_from_file_location("demo", args.module)
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)
import depth_est as de  # noqa: E402
import floor_obstacles as fo  # noqa: E402

M = os.path.expanduser("~/safestep/models")
det = d.TRTDetector(M + "/yolo11n_fp16.engine")
seg = fo.FloorSeg(d.TRTDetector, M + "/segformer_b0_ade_floor_512x288_fp16.engine", every=1)
deng = d.TRTDetector(M + "/depth/da2_metric_indoor_s_518x294_fp16.engine")
W, H = 1280, 720
cor = d.Corridor("0.30,0.70,0.42,0.58,0.45", W, H)
objs = {}
for o in args.obj:
    k, v = o.split("=")
    objs[k] = tuple(int(x) for x in v.split(","))
a, b, step = (int(x) for x in args.frames.split(":"))
dec = {}
with open(os.path.join(args.rec, "decisions.jsonl")) as f:
    for line in f:
        r = json.loads(line)
        if a <= r["i"] <= b:
            dec[r["i"]] = r
out_dir = os.path.expanduser(f"~/safestep/dev_v79/trace/{args.tag}")
os.makedirs(out_dir, exist_ok=True)
rows = []
LN = {0: "other", 1: "floor", 2: "stairs", 3: "unknown"}


def overlap(box, ob):
    return max(d.iou(box, ob), d.contained(box, ob), d.contained(ob, box))


for i in range(a, b + 1, step):
    p = os.path.join(args.rec, f"{i:06d}.jpg")
    frame = cv2.imread(p)
    if frame is None:
        continue
    chw, s, px, py = d.letterbox(frame, det.in_w, det.in_h)
    raw = d.postprocess(det.infer(chw), s, px, py, 0.05, 0.45, W, H)
    lab, _ = seg.update(frame)
    region = fo.corridor_region(cor.poly, W, H, *lab.shape)
    small = cv2.resize(frame, (deng.in_w, deng.in_h), interpolation=cv2.INTER_AREA)
    dmap = np.array(deng.infer(de.preprocess(small)), np.float32).reshape(deng.in_h, deng.in_w)
    fmask = de.floor_mask_for(lab, deng.in_w, deng.in_h)
    live_yolo = [x[:4] for x in raw if x[5] >= 0.40]
    cands, cinfo = fo.floor_candidates(lab, region, W, H, live_yolo, near_frac=0.6)
    h, w = lab.shape
    sx, sy = w / W, h / H
    other = ((lab == fo.OTHER) & region).astype(np.uint8)
    n, comp, stats, _ = cv2.connectedComponentsWithStats(other, connectivity=8)
    rec = {"i": i, "objects": {}}
    for name, ob in objs.items():
        r = {}
        best = sorted(((overlap(x[:4], ob), x) for x in raw), key=lambda t: -t[0])
        best = [(round(o, 2), d.LABELS[x[4]], round(x[5], 2), list(x[:4])) for o, x in best if o >= 0.5][:3]
        r["yolo_any"] = best
        r["yolo_live"] = [bb for bb in best if bb[2] >= 0.40]
        r["corridor_if_detected"] = cor.assess(ob, 0.25, 0.08, was_inside=False)
        c1, r1 = int(ob[0] * sx), int(ob[1] * sy)
        c2, r2 = max(c1 + 1, int(np.ceil(ob[2] * sx))), max(r1 + 1, int(np.ceil(ob[3] * sy)))
        patch = lab[r1:r2, c1:c2]
        r["seg_mix"] = {LN[v]: round(float((patch == v).mean()), 2) for v in range(4)}
        r["in_region_frac"] = round(float(region[r1:r2, c1:c2].mean()), 2)
        ids = collections.Counter(comp[r1:r2, c1:c2][comp[r1:r2, c1:c2] > 0].tolist())
        regs = []
        for cid, cnt in ids.most_common(2):
            x, y, bw, bh, area = stats[cid]
            rbox = [int(x / sx), int(y / sy), int((x + bw) / sx), int((y + bh) / sy)]
            solo = np.where(comp == cid, fo.OTHER, np.where(lab == fo.OTHER, fo.UNKNOWN, lab)).astype(np.uint8)
            cc, ci = fo.floor_candidates(solo, region, W, H, live_yolo, near_frac=0.6)
            verdict = [x for x in ci if x[0] != "at image bottom, floor beside it"]
            regs.append({"px_of_obj": cnt, "region_box": rbox, "region_area": int(area),
                         "obj_share_of_region": round(cnt / area, 2),
                         "verdict": verdict[-1][0] if verdict else "?", "cand_box": cc[0][:4] if cc else None})
        r["regions"] = regs
        z, zi = de.object_depth(dmap, ob, W, H, fmask)
        r["depth_z1"] = None if z is None else round(z, 2)
        r["depth_why"] = zi.get("why", "ok")
        live = dec.get(i)
        if live:
            r["live_tracks"] = [(t["id"], t["label"], t["in"], t["why"][:60], t["decision"][:60])
                                for t in live["tracks"] if overlap(t["box"], ob) >= 0.3]
        else:
            r["live_tracks"] = None
        rec["objects"][name] = r
    rec["floor_cands"] = [list(c[:4]) for c in cands]
    rows.append(rec)
    if i == a or (i - a) // step % 10 == 0:
        vis = frame.copy()
        fo.floor_outline(vis, lab)
        om = cv2.resize(((lab == fo.OTHER) & region).astype(np.uint8) * 255, (W, H), interpolation=cv2.INTER_NEAREST)
        vis[om > 0] = (vis[om > 0] * 0.5 + np.array([0, 0, 255]) * 0.5).astype(np.uint8)
        cv2.polylines(vis, [cor.poly.astype(np.int32)], True, (0, 165, 255), 2)
        for name, ob in objs.items():
            cv2.rectangle(vis, ob[:2], ob[2:], (255, 255, 0), 2)
            cv2.putText(vis, name, (ob[0], ob[1] - 4), 0, 0.6, (255, 255, 0), 2)
        for x in raw:
            if x[5] >= 0.15:
                cv2.rectangle(vis, x[:2], x[2:4], (255, 0, 255), 1)
                cv2.putText(vis, f"{d.LABELS[x[4]]} {x[5]:.2f}", (x[0], x[3] - 3), 0, 0.45, (255, 0, 255), 1)
        cv2.imwrite(os.path.join(out_dir, f"vis_{i}.jpg"), vis)
with open(os.path.join(out_dir, "trace.jsonl"), "w") as f:
    for r in rows:
        f.write(json.dumps(r) + "\n")
# summary per object
print(f"{args.tag}: {len(rows)} frames {a}-{b} step {step}")
for name in objs:
    rs = [r["objects"][name] for r in rows]
    nl = len(rs)
    any_y = sum(1 for r in rs if r["yolo_any"])
    live_y = sum(1 for r in rs if r["yolo_live"])
    cls = collections.Counter(bb[1] for r in rs for bb in r["yolo_any"][:1])
    confs = [r["yolo_any"][0][2] for r in rs if r["yolo_any"]]
    print(f"\n[{name}] box {objs[name]}")
    print(f"  1 detector: any conf>=0.05 in {any_y}/{nl}; >= 0.40 in {live_y}/{nl}; top classes {cls.most_common(4)};"
          f" conf median {np.median(confs) if confs else None}, max {max(confs) if confs else None}")
    print(f"  2 corridor (perfect box): {collections.Counter(str(r['corridor_if_detected']) for r in rs).most_common(2)}")
    mix = {k: round(float(np.mean([r['seg_mix'][k] for r in rs])), 2) for k in LN.values()}
    print(f"  3 floor seg mix in box (mean): {mix}; box inside corridor region {np.mean([r['in_region_frac'] for r in rs]):.2f}")
    v = collections.Counter(r["regions"][0]["verdict"] if r["regions"] else "no 'other' region" for r in rs)
    shares = [r["regions"][0]["obj_share_of_region"] for r in rs if r["regions"]]
    rb = [r["regions"][0]["region_box"] for r in rs if r["regions"]]
    print(f"  4 region verdicts: {v.most_common()}; object share of its region median "
          f"{np.median(shares) if shares else None}; example region box {rb[len(rb) // 2] if rb else None}")
    zs = [r["depth_z1"] for r in rs if r["depth_z1"] is not None]
    print(f"  5 depth z1 median {np.median(zs) if zs else None} ({len(zs)}/{nl} known; "
          f"{collections.Counter(r['depth_why'][:30] for r in rs).most_common(2)})")
    lt = collections.Counter()
    for r in rs:
        if r["live_tracks"] is None:
            lt["(no live log row)"] += 1
        elif not r["live_tracks"]:
            lt["no live track overlaps"] += 1
        else:
            for t in r["live_tracks"]:
                lt[f"{t[1]} in={t[2]} | {t[3][:40]} | {t[4][:45]}"] += 1
    print("  6 live tracking/eligibility:")
    for k, c in lt.most_common(5):
        print(f"     {c:4d}  {k}")
