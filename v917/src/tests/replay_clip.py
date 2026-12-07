#!/usr/bin/env python3
"""Replay a recorded session (detect_demo.py --record) through the SAME alert pipeline, offline.
usage: replay_clip.py CLIP_DIR [--module path/to/detect_demo_version.py] [--floor] [--no-motion]
Prints every alert: frame, time from clip start, track, label, spoken text, naming reason,
repeat classification. Writes CLIP_DIR/alerts_<module>.csv. No voice, no window."""
import argparse, csv, importlib.util, json, os, sys, time
import cv2

ap = argparse.ArgumentParser()
ap.add_argument("clip")
ap.add_argument("--module", default=os.path.expanduser("~/safestep/detect_demo.py"))
ap.add_argument("--floor", action="store_true")
ap.add_argument("--no-motion", action="store_true")
ap.add_argument("--config", default=os.path.expanduser("~/safestep/config/label_naming.json"))
ap.add_argument("--from-wall", default="00:00:00")
ap.add_argument("--to-wall", default="99:99:99")
ap.add_argument("--debug", action="store_true", help="print remembered objects at each alert")
ap.add_argument("--trace", nargs=2, metavar=("FROM", "TO"),
                help="every 5th frame in this wall-clock window, print each tracked object's state and decision")
args = ap.parse_args()

sys.path.insert(0, os.path.expanduser("~/safestep"))
sys.path.insert(0, os.path.expanduser("~/safestep/floor"))
spec = importlib.util.spec_from_file_location("demo_under_test", args.module)
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)
tag = os.path.splitext(os.path.basename(args.module))[0] + ("_nomotion" if args.no_motion else "")

frames = []
for line in open(os.path.join(args.clip, "frames.txt")):
    if line.startswith("#"):
        continue
    name, mono, wall = line.split()
    if args.from_wall <= wall[:8] <= args.to_wall:
        frames.append((name, float(mono), wall))
det = d.TRTDetector(os.path.expanduser("~/safestep/models/yolo11n_fp16.engine"))
naming = {"default_conf": 0.6, "agreement": 0.7, "per_class": {}, "history": 15, "min_frames": 0}
if os.path.exists(args.config):
    naming.update({k: v for k, v in json.load(open(args.config)).items() if not k.startswith("_")})
naming["per_class"] = {k: float(v) for k, v in naming["per_class"].items() if not k.startswith("_")}
if hasattr(d, "LABEL_HISTORY"):
    d.LABEL_HISTORY = int(naming["history"])

first = cv2.imread(os.path.join(args.clip, frames[0][0]))
H, W = first.shape[:2]
cor = d.Corridor("0.30,0.70,0.42,0.58,0.45", W, H)
flt = d.ObstacleFilter(cor)
motion = None if (args.no_motion or not hasattr(d, "MotionEstimator")) else d.MotionEstimator(W, H)
fs = None
if args.floor:
    import floor_obstacles as fo
    fs = fo.FloorSeg(d.TRTDetector, os.path.expanduser(
        "~/safestep/models/segformer_b0_ade_floor_512x288_fp16.engine"), every=2)
    fs.update(first)
    region = fo.corridor_region(cor.poly, W, H, *fs.lab.shape)
    floor_cands = []
takes_shift = "shift" in d.ObstacleFilter.update.__code__.co_varnames
takes_frame = "frame" in d.ObstacleFilter.update.__code__.co_varnames
n_reid = 0
gap_wait = {}          # track id -> time it first became a candidate but had to wait for the gap
gap_waits = []         # (wall, track, label, seconds waited) for warnings delayed by the gap
t0 = frames[0][1]
rows = []
for i, (name, mono, wall) in enumerate(frames):
    frame = cv2.imread(os.path.join(args.clip, name))
    if frame is None:
        continue
    chw, s, px, py = d.letterbox(frame, det.in_w, det.in_h)
    dets = d.postprocess(det.infer(chw), s, px, py, 0.40, 0.45, W, H)
    dx = dy = 0.0
    if motion is not None:
        dx, dy, _ = motion.update(frame)
    if fs is not None:
        lab, ran = fs.update(frame)
        if ran:
            floor_cands, finfo = fo.floor_candidates(lab, region, W, H, [x[:4] for x in dets], near_frac=0.6)
            if args.trace and args.trace[0] <= wall[:8] <= args.trace[1] and i % 4 == 0:
                print(f"  {wall} FLOOR cands={[c[:4] for c in floor_cands]} why={finfo}")
        elif dx or dy:
            floor_cands = [(*d.ObstacleFilter._shift(c[:4], dx, dy), c[4], c[5]) for c in floor_cands]
        dets = dets + floor_cands
    if takes_frame:
        a = flt.update(dets, mono, (dx, dy), frame)
    elif takes_shift:
        a = flt.update(dets, mono, (dx, dy))
    else:
        a = flt.update(dets, mono)
    if args.trace and args.trace[0] <= wall[:8] <= args.trace[1]:
        for st in getattr(flt, "suppress_log", []):
            print(f"  {wall} SUPPRESS #{st[1]} {st[2]}: {st[3]}")
        if i % 5 == 0:
            for tr in flt.tracker.tracks:
                if tr.missed:
                    continue
                inside, reason = flt.status.get(tr.id, (None, ""))
                dec = getattr(flt, "decision", {}).get(tr.id, "")
                print(f"  {wall} #{tr.id:<4} {d.LABELS[tr.cls]:<20} box={list(tr.box)} "
                      f"{'IN ' if inside else 'out'} alerted={int(tr.alerted)} [{reason}] {dec}")
    if hasattr(flt, "suppress_log"):
        flt.suppress_log.clear()
    for tid_, dec in getattr(flt, "decision", {}).items():
        if dec.startswith("waiting for the"):
            gap_wait.setdefault(tid_, mono)
    for rt, rtid, rwhy in getattr(flt, "reid_log", []):
        n_reid += 1
        if args.debug:
            print(f"      (not repeated) #{rtid}: {rwhy}")
    if hasattr(flt, "reid_log"):
        flt.reid_log.clear()
    if a:
        if hasattr(d, "spoken_text") and hasattr(a, "labels"):
            try:
                text, why = d.spoken_text(a.labels, a.cls, naming["default_conf"], naming["agreement"],
                                          naming["per_class"], naming["min_frames"])
            except TypeError:
                text, why = d.spoken_text(a.labels, a.cls, naming["default_conf"], naming["agreement"],
                                          naming["per_class"])
        else:
            text, why = d.alert_text(a.cls, getattr(a, "conf_avg", 1.0), 0.6), ""
        kind, detail = getattr(flt, "last_repeat", ("?", ""))
        if a.id in gap_wait:
            gap_waits.append((wall, a.id, d.LABELS[a.cls] if hasattr(d, "LABELS") else "", mono - gap_wait.pop(a.id)))
        label = d.LABELS[a.cls] if hasattr(d, "LABELS") else d.COCO[a.cls]
        rows.append([i, f"{mono - t0:.2f}", wall, a.id, label, text, why, kind, detail, list(a.box)])
        print(f"f{i:05d} t={mono - t0:6.2f}s {wall} #{a.id:<4} {label:<20} box={list(a.box)} \"{text}\" | {kind}: {detail}")
        if args.debug:
            for r in getattr(flt, "recent", []):
                if r["tid"] != a.id:
                    print(f"      remembered #{r['tid']} {d.LABELS[r['cls']]} predicted box={list(r['box'])} "
                          f"iou={d.iou(r['box'], a.box):.2f} ended={r['ended']} motion={r['motion']:.0f}")
out = os.path.join(args.clip, f"alerts_{tag}.csv")
with open(out, "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["frame", "t", "wall", "track", "label", "spoken", "naming", "repeat_kind", "repeat_detail", "box"])
    w.writerows(rows)
print(f"suppressed re-sightings (same obstacle again after camera motion): {n_reid}")
print(f"warnings delayed by the gap after a previous warning: {len(gap_waits)}"
      + "".join(f"\n   {w} #{t} {lab}: waited {s:.2f} s" for w, t, lab, s in gap_waits))
never = [t for t in gap_wait]
print(f"candidates that waited for the gap and were never warned: {len(never)} {never}")
print(f"{len(rows)} alerts over {frames[-1][1] - t0:.1f} s ({len(frames)} frames) -> {out}")

