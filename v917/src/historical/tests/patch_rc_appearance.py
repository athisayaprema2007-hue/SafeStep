#!/usr/bin/env python3
"""rc_v90: give the hazard layer the raw frame and the filter's appearance signature (appearance revival)."""
import os
import sys

D = os.path.expanduser("~/safestep/rc_v90")


def patch(path, pairs):
    s = open(path).read()
    for old, new in pairs:
        n = s.count(old)
        if n != 1:
            sys.exit(f"{path}: anchor found {n} times: {old[:90]!r}")
        s = s.replace(old, new)
    open(path, "w").write(s)
    print("patched", path)


patch(os.path.join(D, "detect_demo.py"), [
    ('''                    print(f"{ts()} hazard shadow: on, logs {hz.log.name} (never spoken; no 'path clear')", flush=True)''',
     '''                    hz.appearance_fn = ObstacleFilter.appearance     # appearance revival after camera turns
                    print(f"{ts()} hazard shadow: on, logs {hz.log.name} (never spoken; no 'path clear')", flush=True)'''),
    ('''                                    propw.latest() if propw is not None else None, dstat):''',
     '''                                    propw.latest() if propw is not None else None, dstat, frame=frame):'''),
])
patch(os.path.join(D, "tests", "depth_replay.py"), [
    ('''        hz = hazard_layer.HazardShadow(W, H, log_path=os.path.join(out_dir, "hazard.jsonl"),''',
     '''        hz = hazard_layer.HazardShadow(W, H, log_path=os.path.join(out_dir, "hazard.jsonl"),'''),
    ('''            for hd in hz.update(now, (cum_x, cum_y), (dx, dy), base,
                                None if not a else {"id": a.id, "label": d.LABELS[a.cls],
                                                    "box": [int(v) for v in a.box]}, lp, dstat):''',
     '''            hz.appearance_fn = d.ObstacleFilter.appearance
            for hd in hz.update(now, (cum_x, cum_y), (dx, dy), base,
                                None if not a else {"id": a.id, "label": d.LABELS[a.cls],
                                                    "box": [int(v) for v in a.box]}, lp, dstat, frame=frame):'''),
])
