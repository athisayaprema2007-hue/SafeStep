#!/usr/bin/env python3
"""Patch dev_v79/detect_demo.py (a copy of v7.8): add class-independent obstacle PROPOSALS, overlay + log only.
Each anchor must match exactly once; nothing in the warning path is changed."""
import os
import sys

P = os.path.expanduser("~/safestep/dev_v79/detect_demo.py")
s = open(P).read()


def rep(old, new):
    global s
    n = s.count(old)
    if n != 1:
        sys.exit(f"anchor found {n} times: {old[:70]!r}")
    s = s.replace(old, new)


rep('VERSION_LABEL = ("SafeStep v7.8 DEV (v7.7 + depth priority SHADOW log; warnings unchanged) - NOT VALIDATED: "',
    'VERSION_LABEL = ("SafeStep v7.9 DEV (v7.8 + depth-geometry obstacle PROPOSALS, overlay/log only; warnings '
    'unchanged) - NOT VALIDATED: "')
rep('''    ap.add_argument("--prio-band", type=float, default=0.15, help="tentative relative band (not a proven margin)")
''', '''    ap.add_argument("--prio-band", type=float, default=0.15, help="tentative relative band (not a proven margin)")
    ap.add_argument("--proposals", action="store_true",
                    help="v7.9 DEV: class-independent obstacle proposals from depth + floor geometry; overlay and "
                         "logs/proposals_*.jsonl ONLY (never spoken, never a candidate). Needs --depth and --floor")
''')
rep('''        print(f"{ts()} prio shadow: logging the depth-based order to {prio.log.name} (warnings unchanged)", flush=True)
''', '''        print(f"{ts()} prio shadow: logging the depth-based order to {prio.log.name} (warnings unchanged)", flush=True)
    propw = None
    if args.proposals:
        if depth is None or fs is None:
            print(f"{ts()} proposals: OFF (need --depth and --floor)", flush=True)
        else:
            try:
                import obstacle_proposals
                propw = obstacle_proposals.ProposalWorker(
                    frame.shape[1], frame.shape[0], corridor.poly, depth_est.floor_mask_for,
                    log_path=os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs",
                                          time.strftime("proposals_%Y%m%d-%H%M%S.jsonl")),
                    log=lambda m: print(f"{ts()} {m}", flush=True))
                propw.last_seq = -1
                print(f"{ts()} proposals: on, own thread, overlay + {propw.logf.name} only (never spoken)", flush=True)
            except Exception as e:  # noqa: BLE001
                propw = None
                print(f"{ts()} proposals: failed to start ({e.__class__.__name__}: {e}); warnings unaffected",
                      flush=True)
''')
rep('''            stage["depth_use"].append((time.perf_counter() - t_d) * 1000)
''', '''            if propw is not None and df is not None and df.seq != propw.last_seq:
                propw.last_seq = df.seq             # v7.9: hand the new depth map to the proposal thread (no wait)
                propw.offer(df, fs.lab, (cum_x, cum_y),
                            [{"id": t.id, "label": LABELS[t.cls], "box": [int(v) for v in t.box],
                              "decision": flt.decision.get(t.id, "") or ("in" if flt.status.get(t.id, (0,))[0]
                                                                         else "out")}
                             for t in flt.tracker.tracks if t.missed == 0])
            stage["depth_use"].append((time.perf_counter() - t_d) * 1000)
''')
rep('''        if fs is not None:
            fo.floor_outline(frame, fs.lab)
''', '''        if propw is not None:
            lp = propw.latest()
            if lp is not None and mono - lp["t_cap"] <= 1.0:
                pdx, pdy = cum_x - lp["shift"][0], cum_y - lp["shift"][1]
                for p in lp["props"]:
                    if not p["in_path"]:
                        continue
                    x1, y1, x2, y2 = (int(v) for v in ObstacleFilter._shift(p["box"], pdx, pdy))
                    cv2.rectangle(frame, (x1, y1), (x2, y2), (255, 0, 200), 2)
                    cv2.putText(frame, f"P z{p['z']:.1f} h{p['h_max']:.2f}", (x1 + 2, y2 - 6),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 200), 2)
            cv2.putText(frame, "magenta P = depth-geometry proposal (log only, never spoken)"
                        + (f" - OFF: {propw.failed}" if propw.failed else ""),
                        (10, frame.shape[0] - 52), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 200), 1)
        if fs is not None:
            fo.floor_outline(frame, fs.lab)
''')
rep('''        if prio is not None:
            print(f"{ts()} {prio.summary()}", flush=True)
''', '''        if prio is not None:
            print(f"{ts()} {prio.summary()}", flush=True)
    if propw is not None:
        print(f"{ts()} {propw.summary()}", flush=True)
        propw.close()
''')
open(P, "w").write(s)
print("patched", P)
