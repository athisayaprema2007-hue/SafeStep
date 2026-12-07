#!/usr/bin/env python3
"""Patch dev_v80 (copy of v7.9): hazard layer in SHADOW mode in the demo and in the replay tool.
Each anchor must match exactly once. The warning path (ObstacleFilter, Speaker) is not changed."""
import os
import sys

D = os.path.expanduser("~/safestep/dev_v80")


def patch(path, pairs):
    s = open(path).read()
    for old, new in pairs:
        n = s.count(old)
        if n != 1:
            sys.exit(f"{path}: anchor found {n} times: {old[:80]!r}")
        s = s.replace(old, new)
    open(path, "w").write(s)
    print("patched", path)


BASELINE = ('[{"id": t.id, "label": LABELS[t.cls], "box": [int(v) for v in t.box], '
            '"inside": bool(flt.status.get(t.id, (False,))[0]), "alerted": bool(t.alerted), '
            '"decision": flt.decision.get(t.id, "")} for t in flt.tracker.tracks if t.missed == 0]')

patch(os.path.join(D, "detect_demo.py"), [
    ('VERSION_LABEL = ("SafeStep v7.9 DEV (v7.8 + depth-geometry obstacle PROPOSALS, overlay/log only; warnings '
     'unchanged) - NOT VALIDATED: "',
     'VERSION_LABEL = ("SafeStep v8.0 DEV (v7.9 + ongoing-hazard layer in SHADOW: logs what it would say; warnings '
     'unchanged) - NOT VALIDATED: "'),
    ('''    ap.add_argument("--proposals", action="store_true",''',
     '''    ap.add_argument("--hazard-shadow", action="store_true",
                    help="v8.0 DEV: ongoing-hazard layer over proposals + filter tracks; logs WOULD-say decisions to "
                         "logs/hazard_*.jsonl and shows them on screen; never speaks. Needs --proposals")
    ap.add_argument("--proposals", action="store_true",'''),
    ('''                propw.last_seq = -1
''', '''                propw.last_seq = -1
                if args.hazard_shadow:
                    import hazard_layer
                    hz = hazard_layer.HazardShadow(frame.shape[1], frame.shape[0], log_path=os.path.join(
                        os.path.dirname(os.path.abspath(__file__)), "logs",
                        time.strftime("hazard_%Y%m%d-%H%M%S.jsonl")))
                    print(f"{ts()} hazard shadow: on, logs {hz.log.name} (never spoken; no 'path clear')", flush=True)
'''),
    ('''    propw = None
    if args.proposals:''', '''    propw = None
    hz, hz_flash = None, (0.0, "")
    if args.proposals:'''),
    ('''            stage["depth_use"].append((time.perf_counter() - t_d) * 1000)
''', '''            if hz is not None:                     # v8.0: shadow hazard decisions (never spoken)
                for hd in hz.update(mono, (cum_x, cum_y), (dx, dy), ''' + BASELINE + ''',
                                    None if not alert else {"id": alert.id, "label": LABELS[alert.cls],
                                                            "box": [int(v) for v in alert.box]},
                                    propw.latest() if propw is not None else None, dstat):
                    hz_flash = (mono, f"SHADOW would say ({hd['kind']}): obstacle ahead  [{hd['reason'][:40]}]")
                    print(f"{ts()} hazard shadow WOULD SAY ({hd['kind']}) P{hd['ptrack']} z~{hd['z']:.2f} (relative) "
                          f"box {hd['box']}: {hd['reason']}", flush=True)
            stage["depth_use"].append((time.perf_counter() - t_d) * 1000)
'''),
    ('''            cv2.putText(frame, "magenta P = depth-geometry proposal (log only, never spoken)"''',
     '''            if hz is not None:
                if mono - hz_flash[0] <= 2.0:
                    cv2.putText(frame, hz_flash[1], (10, 150), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 0, 200), 2)
                cv2.putText(frame, f"hazard layer: {hz.state[:60]}", (10, frame.shape[0] - 70),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 200), 1)
            cv2.putText(frame, "magenta P = depth-geometry proposal (log only, never spoken)"'''),
    ('''    if propw is not None:
        print(f"{ts()} {propw.summary()}", flush=True)''', '''    if hz is not None:
        print(f"{ts()} {hz.summary()}", flush=True)
        hz.close()
    if propw is not None:
        print(f"{ts()} {propw.summary()}", flush=True)'''),
])

patch(os.path.join(D, "tests", "depth_replay.py"), [
    ('os.path.expanduser("~/safestep/dev_v79/detect_demo.py")', 'os.path.expanduser("~/safestep/dev_v80/detect_demo.py")'),
    ('"depth_v79" + ("_props" if args.proposals else "")',
     '"depth_v80" + ("_hazard" if args.hazard else "_props" if args.proposals else "")'),
    ('ap.add_argument("--proposals", action="store_true", help="v7.9: run the proposal thread as live (log only)")',
     'ap.add_argument("--proposals", action="store_true", help="v7.9: run the proposal thread as live (log only)")\n'
     'ap.add_argument("--hazard", action="store_true", help="v8.0: hazard layer in shadow (implies --proposals)")\n'
     'ap.add_argument("--snap", action="store_true", help="save an annotated frame for every shadow decision")'),
    ('''propw = None
if args.proposals and depth is not None:''', '''propw = None
hz = None
if args.hazard:
    args.proposals = True
if args.proposals and depth is not None:'''),
    ('''    propw.last_seq = -1
loop_ms = []''', '''    propw.last_seq = -1
    if args.hazard:
        import hazard_layer
        hz = hazard_layer.HazardShadow(W, H, log_path=os.path.join(out_dir, "hazard.jsonl"),
                                       wall=lambda: cur_wall[0])
loop_ms = []
hz_rows = []'''),
    ('''        if a:
            zs, why = track_dist.get(a.id, (None, "no sample"))''', '''        if hz is not None:
            flt_ = flt
            base = [{"id": t.id, "label": d.LABELS[t.cls], "box": [int(v) for v in t.box],
                     "inside": bool(flt_.status.get(t.id, (False,))[0]), "alerted": bool(t.alerted),
                     "decision": flt_.decision.get(t.id, "")} for t in flt_.tracker.tracks if t.missed == 0]
            lp = propw.latest()
            for hd in hz.update(now, (cum_x, cum_y), (dx, dy), base,
                                None if not a else {"id": a.id, "label": d.LABELS[a.cls],
                                                    "box": [int(v) for v in a.box]}, lp, dstat):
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
            zs, why = track_dist.get(a.id, (None, "no sample"))'''),
    ('''if propw is not None:
    import time as _t; _t.sleep(1.0); print(propw.summary(), flush=True); propw.close()''',
     '''if propw is not None:
    import time as _t; _t.sleep(1.0); print(propw.summary(), flush=True); propw.close()
if hz is not None:
    print(hz.summary(), flush=True)
    hz.close()'''),
])
