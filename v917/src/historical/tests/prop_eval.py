#!/usr/bin/env python3
"""v7.9 DEV: offline check of class-independent obstacle proposals on saved frames (silent, GPU).
  prop_eval.py REC --frames A:B:STEP --tag NAME [--obj name=x1,y1,x2,y2 ...] [--clear] [--h-min 0.10]
With --obj: does each marked object get ITS OWN in-path proposal (box overlap) and is the order by depth right?
With --clear: a scene whose walking strip holds no obstacle: every in-path proposal is listed (false-proposal
check), with the overlay saved for inspection. Nothing is spoken; the live demo is not involved."""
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
ap.add_argument("--tag", required=True)
ap.add_argument("--obj", action="append", default=[])
ap.add_argument("--clear", action="store_true")
ap.add_argument("--h-min", type=float, default=0.10)
ap.add_argument("--edge", type=float, default=0.08)
ap.add_argument("--vis-every", type=int, default=10)
ap.add_argument("--module", default=os.path.expanduser("~/safestep/dev_v79/detect_demo.py"))
args = ap.parse_args()
sys.path.insert(0, os.path.dirname(args.module))
sys.path.insert(0, os.path.expanduser("~/safestep/floor"))
spec = importlib.util.spec_from_file_location("demo", args.module)
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)
import depth_est as de  # noqa: E402
import floor_obstacles as fo  # noqa: E402
import obstacle_proposals as op  # noqa: E402

M = os.path.expanduser("~/safestep/models")
det = d.TRTDetector(M + "/yolo11n_fp16.engine")
seg = fo.FloorSeg(d.TRTDetector, M + "/segformer_b0_ade_floor_512x288_fp16.engine", every=1)
deng = d.TRTDetector(M + "/depth/da2_metric_indoor_s_518x294_fp16.engine")
W, H = 1280, 720
cor = d.Corridor("0.30,0.70,0.42,0.58,0.45", W, H)
P = op.Proposals(h_min=args.h_min, edge=args.edge)
region = op.region_on_grid(cor.poly, W, H, deng.in_w, deng.in_h)
objs = {o.split("=")[0]: tuple(int(x) for x in o.split("=")[1].split(",")) for o in args.obj}
a, b, step = (int(x) for x in args.frames.split(":"))
out_dir = os.path.expanduser(f"~/safestep/dev_v79/trace/prop_{args.tag}")
os.makedirs(out_dir, exist_ok=True)
log = open(os.path.join(out_dir, "proposals.jsonl"), "w")


def match(pbox, ob):
    return max(d.iou(pbox, ob), d.contained(pbox, ob))      # proposal mostly inside the object box


stats = collections.Counter()
own = collections.defaultdict(int)
zpair = []
inpath_counts, fit_fail = [], collections.Counter()
nfr = 0
times = []
for i in range(a, b + 1, step):
    frame = cv2.imread(os.path.join(args.rec, f"{i:06d}.jpg"))
    if frame is None:
        continue
    nfr += 1
    lab, _ = seg.update(frame)
    small = cv2.resize(frame, (deng.in_w, deng.in_h), interpolation=cv2.INTER_AREA)
    dm = np.array(deng.infer(de.preprocess(small)), np.float32).reshape(deng.in_h, deng.in_w)
    ok = np.isfinite(dm) & (dm > 0.05) & (dm < 19.98)
    dm[~ok] = np.nan
    fm = de.floor_mask_for(lab, deng.in_w, deng.in_h)
    import time
    t0 = time.perf_counter()
    props, info = P.propose(dm, fm, region, W, H)
    times.append((time.perf_counter() - t0) * 1000)
    chw, s, px, py = d.letterbox(frame, det.in_w, det.in_h)
    yolo = d.postprocess(det.infer(chw), s, px, py, 0.40, 0.45, W, H)
    if "why" in info and not props:
        fit_fail[info["why"][:45]] += 1
    inp = [p for p in props if p["in_path"]]
    inpath_counts.append(len(inp))
    for p in inp:
        p["yolo"] = [d.LABELS[y[4]] for y in yolo if max(d.iou(p["box"], y[:4]), d.contained(p["box"], y[:4])) >= 0.5]
    rec = {"i": i, "info": {k: v for k, v in info.items() if k != "coef"}, "in_path": inp,
           "n_other": len(props) - len(inp)}
    if objs:
        got = {}
        for name, ob in objs.items():
            ms = [(match(p["box"], ob), p) for p in inp]
            ms = [(m, p) for m, p in ms if m >= 0.5]
            if ms:
                m, p = max(ms, key=lambda t: t[0])
                got[name] = p
                own[name] += 1
        rec["matched"] = {k: v["box"] for k, v in got.items()}
        shared = len(got) == 2 and list(got.values())[0] is list(got.values())[1]
        stats["same proposal for both" if shared else f"objects matched {len(got)}"] += 1
        if len(got) == 2 and not shared:
            zpair.append(tuple(got[k]["z"] for k in objs))
        rec["unmatched_in_path"] = [p["box"] for p in inp if all(match(p["box"], ob) < 0.5 for ob in objs.values())]
    log.write(json.dumps(rec) + "\n")
    if (i - a) // step % args.vis_every == 0:
        vis = frame.copy()
        coef, _ = P.fit_floor(dm, fm)
        if coef is not None:
            hm = P.height_map(dm, coef)
            ob = (np.nan_to_num(hm, nan=0) >= args.h_min).astype(np.uint8) * 255
            ob = cv2.resize(ob, (W, H), interpolation=cv2.INTER_NEAREST)
            vis[ob > 0] = (vis[ob > 0] * 0.6 + np.array([255, 0, 160]) * 0.4).astype(np.uint8)
        fo.floor_outline(vis, lab)
        cv2.polylines(vis, [cor.poly.astype(np.int32)], True, (0, 165, 255), 2)
        for name, obb in objs.items():
            cv2.rectangle(vis, obb[:2], obb[2:], (255, 255, 0), 1)
        for p in props:
            col = (0, 0, 255) if p["in_path"] else (160, 160, 160)
            x1, y1, x2, y2 = p["box"]
            cv2.rectangle(vis, (x1, y1), (x2, y2), col, 2)
            cv2.putText(vis, f"z{p['z']:.2f} h{p['h_max']:.2f}", (x1, max(12, y1 - 4)), 0, 0.5, col, 2)
        cv2.putText(vis, f"{info.get('why', 'fit ok')} res {info.get('res_med')} hor {info.get('horizon_row_frac')}",
                    (10, 25), 0, 0.6, (0, 255, 255), 2)
        cv2.imwrite(os.path.join(out_dir, f"vis_{i}.jpg"), vis)
log.close()
print(f"[{args.tag}] {nfr} frames {a}-{b} step {step}; h_min {args.h_min}; proposal time median "
      f"{np.median(times):.1f} ms; floor fit failures {dict(fit_fail)}")
c = collections.Counter(inpath_counts)
print(f"  in-path proposals per frame: {sorted(c.items())}")
if objs:
    for k in objs:
        print(f"  {k}: own in-path proposal in {own[k]}/{nfr}")
    print(f"  per-frame: {dict(stats)}")
    if zpair:
        names = list(objs)
        right = sum(1 for z in zpair if (z[0] < z[1]) == (objs[names[0]][3] > objs[names[1]][3]))
        print(f"  both separate in {len(zpair)} frames; depth order (lower base = nearer) right in {right}/{len(zpair)};"
              f" median z {names[0]} {np.median([z[0] for z in zpair]):.2f} vs {names[1]} {np.median([z[1] for z in zpair]):.2f}")
    un = collections.Counter()
    for line in open(os.path.join(out_dir, "proposals.jsonl")):
        r = json.loads(line)
        for bx in r.get("unmatched_in_path", []):
            un[(bx[0] // 80 * 80, bx[3] // 80 * 80)] += 1
    print(f"  other in-path proposals (x1, base binned 80 px): {un.most_common(6)}")
else:
    loc = collections.Counter()
    ys = collections.Counter()
    for line in open(os.path.join(out_dir, "proposals.jsonl")):
        r = json.loads(line)
        for p in r["in_path"]:
            loc[(p["box"][0] // 80 * 80, p["box"][3] // 80 * 80)] += 1
            ys[",".join(p["yolo"]) or "-"] += 1
    print(f"  in-path proposal locations (x1, base binned 80 px): {loc.most_common(8)}")
    print(f"  YOLO label on those proposals: {ys.most_common(6)}")
