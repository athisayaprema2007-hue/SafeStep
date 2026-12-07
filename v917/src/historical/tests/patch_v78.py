#!/usr/bin/env python3
"""Patch ~/safestep/dev_v78 (a copy of dev_v77) into v7.8 DEV: relative-depth prioritisation in SHADOW mode.
Warnings, speech and metre handling are unchanged; metre announcements stay disabled."""
import os
import re

D = os.path.expanduser("~/safestep/dev_v78")


def patch(path, pairs):
    p = os.path.join(D, path)
    s = open(p, encoding="utf-8").read()
    for old, new in pairs:
        assert s.count(old) == 1, (path, old[:60], s.count(old))
        s = s.replace(old, new)
    open(p, "w", encoding="utf-8").write(s)
    print("patched", path)


patch("detect_demo.py", [
    ('VERSION_LABEL = ("SafeStep v7.7 DEV (v7.6c + camera depth ESTIMATES, display/log only) - NOT VALIDATED: "',
     'VERSION_LABEL = ("SafeStep v7.8 DEV (v7.7 + depth priority SHADOW log; warnings unchanged) - NOT VALIDATED: "'),
    ("        self.persist_s = persist_s           # v7.6: window for gap-tolerant confirmation\n",
     "        self.persist_s = persist_s           # v7.6: window for gap-tolerant confirmation\n"
     "        self.prio_hook = None                # v7.8 DEV: shadow depth prioritisation (logs only)\n"
     "        self.prio_apply = False              # v7.8 DEV: True ONLY in replays (counterfactual check)\n"),
    ("        t = max(candidates, key=lambda c: (coverage(c), c.box[3]))\n",
     "        t = max(candidates, key=lambda c: (coverage(c), c.box[3]))\n"
     "        if self.prio_hook is not None:       # v7.8 DEV: proposal is logged; live it never changes t\n"
     "            prop = self.prio_hook(candidates, t, coverage, now)\n"
     "            if self.prio_apply and prop is not None:\n"
     "                t = prop\n"),
    ('    ap.add_argument("--depth-log", action="store_true", help="per-object depth estimates to logs/depth_*.jsonl")\n',
     '    ap.add_argument("--depth-log", action="store_true", help="per-object depth estimates to logs/depth_*.jsonl")\n'
     '    ap.add_argument("--prio-shadow", action="store_true",\n'
     '                    help="v7.8 DEV: log the depth-based order next to the existing one (never changes warnings)")\n'
     '    ap.add_argument("--prio-band", type=float, default=0.15, help="tentative relative band (not a proven margin)")\n'),
    ("    sensors = SensorMonitor(args.sensor_state) if args.sensors else None\n",
     "    prio = None\n"
     "    if depth is not None and args.prio_shadow:\n"
     "        import prio_shadow\n"
     "        prio = prio_shadow.PrioShadow(depth, frame.shape[1], frame.shape[0], log_path=os.path.join(\n"
     "            os.path.dirname(os.path.abspath(__file__)), \"logs\", time.strftime(\"prio_%Y%m%d-%H%M%S.jsonl\")),\n"
     "            band=args.prio_band)\n"
     "        flt.prio_hook = prio.choose\n"
     "        print(f\"{ts()} prio shadow: logging the depth-based order to {prio.log.name} (warnings unchanged)\", flush=True)\n"
     "    sensors = SensorMonitor(args.sensor_state) if args.sensors else None\n"),
    ("        alert = flt.update(dets, mono, (dx, dy), frame)\n",
     "        if prio is not None:\n"
     "            prio.set_frame(mono, cum_x, cum_y, fs.lab if fs is not None else None)\n"
     "        alert = flt.update(dets, mono, (dx, dy), frame)\n"),
    ("        depth.close()\n",
     "        depth.close()\n"
     "        if prio is not None:\n"
     "            print(f\"{ts()} {prio.summary()}\", flush=True)\n"),
])

patch("supervisor.py", [
    ('time.strftime("v77_%Y%m%d-%H%M%S")', 'time.strftime("v78_%Y%m%d-%H%M%S")'),
    ('(["--depth", "--depth-log"] if a.depth else [])', '(["--depth", "--depth-log", "--prio-shadow"] if a.depth else [])'),
])
for f in ("supervisor.py", "start.sh", "stop.sh"):
    p = os.path.join(D, f)
    s = open(p, encoding="utf-8").read()
    s = s.replace("dev_v77", "dev_v78").replace("v7.7 DEV", "v7.8 DEV").replace("SafeStep v7.7", "SafeStep v7.8")
    open(p, "w", encoding="utf-8").write(s)
    print("renamed in", f)

# replay tool: default module -> dev_v78, add --prio-apply / --prio-band (shadow logging always on with depth)
patch("tests/depth_replay.py", [
    ('ap.add_argument("--module", default=os.path.expanduser("~/safestep/dev_v77/detect_demo.py"))',
     'ap.add_argument("--module", default=os.path.expanduser("~/safestep/dev_v78/detect_demo.py"))\n'
     'ap.add_argument("--prio-apply", action="store_true", help="REPLAY ONLY: announce the depth-based proposal")\n'
     'ap.add_argument("--prio-band", type=float, default=0.15)'),
    ('out_dir = args.out or os.path.join(args.clip, "depth_v77" + ("_nodepth" if args.no_depth else "")',
     'out_dir = args.out or os.path.join(args.clip, "depth_v78" + ("_prioapply" if args.prio_apply else "") + ("_nodepth" if args.no_depth else "")'),
    ("    dist = depth_est.DistanceTracker()\n",
     "    dist = depth_est.DistanceTracker()\n"
     "    import prio_shadow\n"
     "    prio = prio_shadow.PrioShadow(depth, W, H, log_path=os.path.join(out_dir, 'prio.jsonl'), band=args.prio_band,\n"
     "                                  apply=args.prio_apply, clock=rclock, wall=lambda: cur_wall[0])\n"
     "    flt.prio_hook = prio.choose\n"
     "    flt.prio_apply = args.prio_apply\n"),
    ("    dets = dets + floor_cands\n    a = flt.update(dets, mono, (dx, dy), frame)\n",
     "    dets = dets + floor_cands\n"
     "    cur_wall[0] = wall\n"
     "    if depth is not None:\n"
     "        prio.set_frame(rclock(), cum_x, cum_y, fs.lab)\n"
     "    a = flt.update(dets, mono, (dx, dy), frame)\n"),
    ("cum_x = cum_y = 0.0\n", "cum_x = cum_y = 0.0\ncur_wall = ['']\n"),
    ('              "unknown reasons: " + ", ".join(f"{k} {v}" for k, v in reasons.most_common()),\n',
     '              "unknown reasons: " + ", ".join(f"{k} {v}" for k, v in reasons.most_common()),\n'
     '              prio.summary() + (" [APPLIED in this replay]" if args.prio_apply else " [shadow]"),\n'),
])
