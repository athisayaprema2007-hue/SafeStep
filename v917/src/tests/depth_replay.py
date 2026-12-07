#!/usr/bin/env python3
"""v7.7 DEV: replay a recorded clip through YOLO + floor model + the v7.7 filter WITH the depth worker, exactly as the
demo uses it (latest-frame worker thread, capture timestamps, camera-shift compensation, floor mask), but paced at
the recording's own frame times so depth age and replacement behave like live.
Outputs (CLIP/depth_v77/): alerts.csv, estimates.jsonl, summary.txt.
  depth_replay.py CLIP [--no-depth] [--fail-depth-at S] [--from-wall HH:MM:SS --to-wall HH:MM:SS] [--realtime]
--no-depth: same pipeline without depth (to prove the warnings are identical).
--fail-depth-at S: the depth engine raises after S seconds (to prove warnings continue, distances turn unknown).
Silent: no voice, no window. Estimates are the MODEL's, not measurements."""
import argparse
import collections
import json
import os
import statistics as st
import sys
import time

import cv2
import numpy as np

ap = argparse.ArgumentParser()
ap.add_argument("clip")
ap.add_argument("--module", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "detect_demo.py"),
                help="v9.4: defaults to the build this tool sits in (provenance.json records what was loaded)")
ap.add_argument("--prio-apply", action="store_true", help="REPLAY ONLY: announce the depth-based proposal")
ap.add_argument("--prio-band", type=float, default=0.15)
ap.add_argument("--no-depth", action="store_true")
ap.add_argument("--proposals", action="store_true", help="v7.9: run the proposal thread as live (log only)")
ap.add_argument("--hazard", action="store_true", help="v8.0: hazard layer in shadow (implies --proposals)")
ap.add_argument("--snap", action="store_true", help="save an annotated frame for every shadow decision")
ap.add_argument("--sync", action="store_true", help="deterministic offline A/B mode: wait for each map's proposals")
ap.add_argument("--fail-depth-at", type=float, default=None)
ap.add_argument("--from-wall", default="00:00:00")
ap.add_argument("--to-wall", default="99:99:99")
ap.add_argument("--hz", type=float, default=5.0)
ap.add_argument("--realtime", action="store_true", help="sleep to keep the recording's frame times (live-like)")
ap.add_argument("--out", default=None)
args = ap.parse_args()

HERE = os.path.dirname(os.path.dirname(os.path.abspath(args.module)))
sys.path.insert(0, os.path.dirname(os.path.abspath(args.module)))
sys.path.insert(0, os.path.expanduser("~/safestep/floor"))
import importlib.util  # noqa: E402
spec = importlib.util.spec_from_file_location("demo_v77", args.module)
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)
import depth_est  # noqa: E402
import floor_obstacles as fo  # noqa: E402

frames = []
for line in open(os.path.join(args.clip, "frames.txt")):
    if line.startswith("#") or line.startswith("DROPPED"):
        continue
    name, mono, wall = line.split()
    if args.from_wall <= wall[:8] <= args.to_wall:
        frames.append((name, float(mono), wall))
out_dir = args.out or os.path.join(args.clip, "depth_v80" + ("_hazard" if args.hazard else "_props" if args.proposals else "") + ("_prioapply" if args.prio_apply else "") + ("_nodepth" if args.no_depth else "")
                                   + (f"_fail{args.fail_depth_at:g}" if args.fail_depth_at is not None else ""))
os.makedirs(out_dir, exist_ok=True)
det = d.TRTDetector(os.path.expanduser("~/safestep/models/yolo11n_fp16.engine"))
first = cv2.imread(os.path.join(args.clip, frames[0][0]))
H, W = first.shape[:2]
cor = d.Corridor("0.30,0.70,0.42,0.58,0.45", W, H)
flt = d.ObstacleFilter(cor)
motion = d.MotionEstimator(W, H)
fs = fo.FloorSeg(d.TRTDetector, os.path.expanduser("~/safestep/models/segformer_b0_ade_floor_512x288_fp16.engine"),
                 every=2)
fs.update(first)
region = fo.corridor_region(cor.poly, W, H, *fs.lab.shape)
floor_cands = []

# replay clock: the recording's own monotonic times (so ages and rates are like live)
t_rec0 = frames[0][1]
t_wall0 = time.monotonic()
clock_off = [0.0]


def rclock():
    return time.monotonic() - t_wall0 + t_rec0 if args.realtime else clock_off[0]


depth = dist = None
if not args.no_depth:
    class FailAfter:
        def __init__(self, eng, after):
            self.eng, self.after, self.in_w, self.in_h = eng, after, eng.in_w, eng.in_h

        def infer(self, chw):
            if self.after is not None and rclock() - t_rec0 > self.after:
                raise SystemExit("TensorRT execute failed (INJECTED by --fail-depth-at)")
            return self.eng.infer(chw)

    eng_path = os.path.expanduser("~/safestep/models/depth/da2_metric_indoor_s_518x294_fp16.engine")
    depth = depth_est.DepthWorker(lambda: FailAfter(d.TRTDetector(eng_path), args.fail_depth_at), hz=args.hz,
                                  clock=rclock, log=lambda m: print(m, flush=True))
    dist = depth_est.DistanceTracker()
    import prio_shadow
    prio = prio_shadow.PrioShadow(depth, W, H, log_path=os.path.join(out_dir, 'prio.jsonl'), band=args.prio_band,
                                  apply=args.prio_apply, clock=rclock, wall=lambda: cur_wall[0])
    flt.prio_hook = prio.choose
    flt.prio_apply = args.prio_apply
    t_w = time.monotonic()
    while depth.status == "loading" and time.monotonic() - t_w < 60:
        time.sleep(0.05)
    print("depth status", depth.status, depth.why, flush=True)
propw = None
hz = None
if args.hazard:
    args.proposals = True
if args.proposals and depth is not None:
    import obstacle_proposals
    propw = obstacle_proposals.ProposalWorker(W, H, cor.poly, depth_est.floor_mask_for, log_path=os.path.join(out_dir, "proposals.jsonl"), process=True)
    propw.last_seq = -1
    if args.hazard:
        import hazard_layer
        hz = hazard_layer.HazardShadow(W, H, log_path=os.path.join(out_dir, "hazard.jsonl"), idlog_path=os.path.join(out_dir, "identity.jsonl"), corridor=cor,
                                       wall=lambda: cur_wall[0])
loop_ms = []
hz_rows = []

cum_x = cum_y = 0.0
cur_wall = ['']
fmask_seq, fmask = -1, None
alerts, est_log = [], open(os.path.join(out_dir, "estimates.jsonl"), "w")
track_dist = {}
per_track = collections.defaultdict(list)          # tid -> [(t, z_shown)]
reasons = collections.Counter()
ages, lat = [], []
n_known = n_obs = 0
t_proc0 = time.monotonic()
for i, (name, mono, wall) in enumerate(frames):
    if not args.realtime:
        clock_off[0] = mono
    else:
        wait = (mono - t_rec0) - (time.monotonic() - t_wall0)
        if wait > 0:
            time.sleep(wait)
    frame = cv2.imread(os.path.join(args.clip, name))
    if frame is None:
        continue
    t_cap = mono
    t_loop0 = time.perf_counter()
    chw, s, px, py = d.letterbox(frame, det.in_w, det.in_h)
    dets = d.postprocess(det.infer(chw), s, px, py, 0.40, 0.45, W, H)
    dx, dy, _ = motion.update(frame)
    cum_x += dx
    cum_y += dy
    if depth is not None and depth.wants(rclock()):
        depth.submit(cv2.resize(frame, (depth.in_w, depth.in_h), interpolation=cv2.INTER_AREA), t_cap, (cum_x, cum_y))
        if not args.realtime:                        # offline: let the worker finish (as if at the live rate)
            t_w = time.monotonic()
            while depth.busy_since is not None or depth._slot is not None:
                if time.monotonic() - t_w > 5:
                    break
                time.sleep(0.002)
    lab, ran = fs.update(frame)
    if ran:
        floor_cands, _ = fo.floor_candidates(lab, region, W, H, [x[:4] for x in dets], near_frac=0.6)
    elif dx or dy:
        floor_cands = [(*d.ObstacleFilter._shift(c[:4], dx, dy), c[4], c[5]) for c in floor_cands]
    dets = dets + floor_cands
    cur_wall[0] = wall
    if depth is not None:
        prio.set_frame(rclock(), cum_x, cum_y, fs.lab)
    a = flt.update(dets, mono, (dx, dy), frame)
    loop_ms.append((time.perf_counter() - t_loop0) * 1000)
    if a:
        alerts.append((wall, a.id, d.LABELS[a.cls], tuple(int(v) for v in a.box)))
    if depth is not None:
        now = rclock()
        dstat = depth.health(now)
        df = depth.latest() if dstat == "ok" else None
        if df is not None:
            ages.append(now - df.t_cap)
            if df.seq != fmask_seq:
                fmask_seq = df.seq
                fmask = depth_est.floor_mask_for(fs.lab, df.depth.shape[1], df.depth.shape[0])
        live = set()
        for t in flt.tracker.tracks:
            live.add(t.id)                 # history kept while the tracker keeps the track
            if t.missed:                   # (2026-11-14 fix: a one-frame miss wiped it -> never shown)
                continue
            moved, info = 0.0, None
            if df is not None:
                ddx, ddy = cum_x - df.shift[0], cum_y - df.shift[1]
                moved = abs(ddx) + abs(ddy)
                if moved <= dist.max_shift_px and dist.last_seq.get(t.id) != df.seq:
                    z, info = depth_est.object_depth(df.depth, depth_est.shift_box(t.box, ddx, ddy), W, H, fmask)
                    dist.observe(t.id, df, z)
            zs, why = dist.estimate(t.id, now, df, moved, dstat)
            track_dist[t.id] = (zs, why)
            inside = flt.status.get(t.id, (False, ""))[0]
            n_obs += 1
            n_known += zs is not None
            reasons[why.split(" (")[0] if zs is None else "known"] += 1
            if zs is not None:
                per_track[t.id].append((mono, zs, inside, d.LABELS[t.cls], tuple(t.box)))
            if info is not None:
                est_log.write(json.dumps({"wall": wall, "t": round(mono, 3), "id": t.id, "label": d.LABELS[t.cls],
                                          "in": inside, "box": [int(v) for v in t.box],
                                          "z_sample": None if dist.hist[t.id][-1][1] is None else
                                          round(dist.hist[t.id][-1][1], 3), "z_shown": None if zs is None
                                          else round(zs, 3), "why": why, "info": info}) + "\n")
        dist.forget_missing(live)
        if propw is not None and df is not None and df.seq != propw.last_seq:
            propw.last_seq = df.seq
            propw.offer(df, fs.lab, (cum_x, cum_y), [{"id": t.id, "label": d.LABELS[t.cls], "box": [int(v) for v in t.box], "decision": flt.decision.get(t.id, "") or ("in" if flt.status.get(t.id, (0,))[0] else "out")} for t in flt.tracker.tracks if t.missed == 0])
            if args.sync and not args.realtime:
                t_w = time.monotonic()
                while (propw.latest() is None or propw.latest()["seq"] != df.seq) and propw.failed is None \
                        and time.monotonic() - t_w < 5.0:
                    time.sleep(0.002)
        if hz is not None:
            flt_ = flt
            base = [{"id": t.id, "label": d.LABELS[t.cls], "box": [int(v) for v in t.box],
                     "inside": bool(flt_.status.get(t.id, (False,))[0]), "alerted": bool(t.alerted),
                     "decision": flt_.decision.get(t.id, "")} for t in flt_.tracker.tracks if t.missed == 0]
            lp = propw.latest()
            hz.appearance_fn = d.ObstacleFilter.appearance
            for hd in hz.update(now, (cum_x, cum_y), (dx, dy), base,
                                None if not a else {"id": a.id, "label": d.LABELS[a.cls],
                                                    "box": [int(v) for v in a.box]}, lp, dstat, frame=frame):
                hz_rows.append((wall, hd))
                if args.snap:
                    v = frame.copy()
                    x1, y1, x2, y2 = hd["box"]
                    cv2.rectangle(v, (x1, y1), (x2, y2), (255, 0, 200), 3)
                    for b in base:
                        if b["inside"]:
                            cv2.rectangle(v, tuple(b["box"][:2]), tuple(b["box"][2:]), (0, 0, 255) if b["alerted"]
                                          else (0, 200, 255), 1)
                    cv2.putText(v, f"{wall} SHADOW {hd['kind']} P{hd['ptrack']} z{hd['z']:.2f}: {hd['reason'][:50]}",
                                (10, 30), 0, 0.6, (255, 0, 200), 2)
                    cv2.imwrite(os.path.join(out_dir, f"shadow_{wall.replace(':', '')}_{hd['ptrack']}.jpg"), v)
        if a:
            zs, why = track_dist.get(a.id, (None, "no sample"))
            alerts[-1] = alerts[-1] + (None if zs is None else round(zs, 2), why)
proc_s = time.monotonic() - t_proc0
import numpy as _np
print(f"read->decision ms: median {_np.median(loop_ms):.1f} p95 {_np.percentile(loop_ms, 95):.1f} max {max(loop_ms):.1f}", flush=True)
if propw is not None:
    import time as _t; _t.sleep(1.0); print(propw.summary(), flush=True); propw.close()
if hz is not None:
    print(hz.summary(), flush=True)
    hz.close()
est_log.close()
if depth is not None:
    depth.close()

with open(os.path.join(out_dir, "alerts.csv"), "w") as f:
    for row in alerts:
        f.write(",".join(str(x).replace(",", ";") for x in row) + "\n")

# stability: for each track with >= 10 shown values while the CAMERA was still and the box did not move much,
# the spread of the shown estimate (the true distance is constant in those stretches, the estimate should be too)
stab = []
for tid, rows in per_track.items():
    if len(rows) < 10:
        continue
    zs = [r[1] for r in rows]
    boxes = np.array([r[4] for r in rows], float)
    box_move = float(np.max(np.ptp(boxes, axis=0)))
    stab.append((tid, rows[0][3], len(rows), st.median(zs), (np.percentile(zs, 90) - np.percentile(zs, 10)),
                 box_move, any(r[2] for r in rows)))
lines = [f"clip {args.clip}  frames {len(frames)}  {('NO DEPTH' if args.no_depth else 'depth on')}"
         f"{'' if args.fail_depth_at is None else f'  depth FAILS at {args.fail_depth_at} s'}  processing {proc_s:.0f} s",
         f"warnings: {len(alerts)}"]
for r in alerts:
    lines.append("  " + " ".join(str(x) for x in r))
if depth is not None:
    lines += [f"depth inferences {depth.n_done}, implausible {depth.n_bad}, replaced {depth.n_replaced}, "
              f"median {np.median(depth.ms_hist) if depth.ms_hist else 0:.1f} ms (replay; GPU shared with YOLO+floor)",
              f"depth age when used: median {np.median(ages) if ages else -1:.3f} s, p95 "
              f"{np.percentile(ages, 95) if ages else -1:.3f} s",
              f"track-frames with a shown estimate: {n_known}/{n_obs} ({100 * n_known / max(n_obs, 1):.0f}%)",
              "unknown reasons: " + ", ".join(f"{k} {v}" for k, v in reasons.most_common()),
              prio.summary() + (" [APPLIED in this replay]" if args.prio_apply else " [shadow]"),
              "stability per track (>= 10 shown values): id label n median_m spread_p10_p90_m box_motion_px in_path"]
    for s_ in sorted(stab, key=lambda x: -x[2])[:25]:
        lines.append(f"  #{s_[0]} {s_[1]} n={s_[2]} median={s_[3]:.2f} spread={s_[4]:.2f} "
                     f"rel={s_[4] / max(s_[3], 0.01):.0%} box_move={s_[5]:.0f} {'IN' if s_[6] else 'out'}")
    still = [s_ for s_ in stab if s_[5] < 60]
    if still:
        rel = [s_[4] / max(s_[3], 0.01) for s_ in still]
        lines.append(f"tracks whose box stayed within 60 px: {len(still)}; relative spread median {np.median(rel):.0%}, "
                     f"max {max(rel):.0%}")
open(os.path.join(out_dir, "summary.txt"), "w").write("\n".join(lines) + "\n")
print("\n".join(lines))


# ---- v9.1 (owner 2026-11-15 13:15): record exactly which code this replay loaded. On 2026-11-15 the default --module
# pointed at rc_v90, so "dev_v91" replays silently ran the RC's hazard layer. Written to OUT/provenance.json and printed.
import hashlib as _hashlib


def _sha256(path):
    try:
        return _hashlib.sha256(open(path, "rb").read()).hexdigest()
    except OSError as e:
        return f"unreadable: {e}"


_root = os.path.realpath(os.path.expanduser("~/safestep"))
_loaded = {}
for _name, _mod in sorted(sys.modules.items()):
    _f = getattr(_mod, "__file__", None)
    if _f and os.path.realpath(_f).startswith(_root):
        _loaded[_name] = {"path": os.path.realpath(_f), "sha256": _sha256(os.path.realpath(_f))}
_prov = {"argv": sys.argv, "cwd": os.getcwd(), "finished": time.strftime("%Y-%m-%d %H:%M:%S"),
         "replay_tool": {"path": os.path.realpath(__file__), "sha256": _sha256(os.path.realpath(__file__))},
         "module_argument": {"path": os.path.realpath(args.module), "sha256": _sha256(os.path.realpath(args.module))},
         "loaded_safestep_modules": _loaded}
json.dump(_prov, open(os.path.join(out_dir, "provenance.json"), "w"), indent=1)
print("PROVENANCE module_argument", _prov["module_argument"]["path"], _prov["module_argument"]["sha256"][:16])
for _name, _v in _loaded.items():
    print("PROVENANCE loaded", _name, _v["path"], _v["sha256"][:16])
