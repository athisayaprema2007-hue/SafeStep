#!/usr/bin/env python3
"""Patch ~/safestep/rc_v90 (copy of dev_v82): release-candidate integration.
- --hazard-speak (DEFAULT OFF): hazard-layer decisions are spoken with the SAME generic phrase and priority as the
  filter's unnamed-obstacle warnings ("Obstacle ahead"), dropped if the obstruction is no longer seen. Off = logged
  and shown only (as in v8.0-8.2). Speech for the new layer stays off until an announced listening check.
- The buddy's state gets the layer's unnamed in-path obstructions (only while the layer is fresh).
- Supervisor: --hazard-speak passes through; logs in ~/safestep/logs/rc90_*.
Each anchor must match exactly once."""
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
    ("SafeStep v8.2 DEV (v8.0 + obstacle IDENTITY separated from warning memory; SHADOW only; warnings unchanged)",
     "SafeStep v9.0 RC (v7.6c warnings + depth-geometry hazard layer; new-layer speech OFF unless --hazard-speak)"),
    ('''    ap.add_argument("--hazard-shadow", action="store_true",''',
     '''    ap.add_argument("--hazard-speak", action="store_true",
                    help="v9.0 RC: SPEAK hazard-layer decisions (generic 'Obstacle ahead', warning priority). OFF by "
                         "default until an announced listening check; without it decisions are logged/shown only")
    ap.add_argument("--hazard-shadow", action="store_true",'''),
    ('''                    hz_flash = (mono, f"SHADOW would say ({hd['kind']}): obstacle ahead  [{hd['reason'][:40]}]")''',
     '''                    if args.hazard_speak:
                        speaker.say(GENERIC, still_valid=lambda pid=hd["ptrack"]: hz.track_active(pid, time.monotonic()),
                                    priority=PRIO_WARNING, protect_s=OBSTACLE_PROTECT_S)
                    hz_flash = (mono, f"{'SAID' if args.hazard_speak else 'SHADOW would say'} ({hd['kind']}): "
                                      f"obstacle ahead  [{hd['reason'][:40]}]")'''),
    ('''                link.publish(mono, buddy_link.build_state(
                    mono, VERSION_LABEL, fps, speaker, flt, LABELS,
                    lambda t: spoken_text(t.labels, t.cls, naming["default_conf"], naming["agreement"],
                                          naming["per_class"], naming["min_frames"]),
                    frame.shape[1], cam_now, problems, snap, PRIO_WARNING))''',
     '''                st_ = buddy_link.build_state(
                    mono, VERSION_LABEL, fps, speaker, flt, LABELS,
                    lambda t: spoken_text(t.labels, t.cls, naming["default_conf"], naming["agreement"],
                                          naming["per_class"], naming["min_frames"]),
                    frame.shape[1], cam_now, problems, snap, PRIO_WARNING)
                if hz is not None:                     # v9.0 RC: unnamed in-path obstructions from the hazard layer
                    try:
                        st_["objects"] = (st_.get("objects") or []) + hz.state_objects(frame.shape[1], mono)
                        st_["hazard_layer"] = hz.state
                    except Exception:  # noqa: BLE001
                        pass
                link.publish(mono, st_)'''),
])
patch(os.path.join(D, "supervisor.py"), [
    ('''    ap.add_argument("--no-speak", action="store_true", help="tests: log instead of speaking")''',
     '''    ap.add_argument("--no-speak", action="store_true", help="tests: log instead of speaking")
    ap.add_argument("--hazard-speak", action="store_true",
                    help="v9.0 RC: speak the hazard layer's decisions (OFF by default; listening check first)")'''),
    ('''"--prio-shadow", "--proposals", "--hazard-shadow"] if a.depth else [])''',
     '''"--prio-shadow", "--proposals", "--hazard-shadow"] if a.depth else [])
                + (["--hazard-speak"] if a.depth and a.hazard_speak else [])'''),
])
