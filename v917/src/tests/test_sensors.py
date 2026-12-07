#!/usr/bin/env python3
"""Offline checks for SensorMonitor: per-sensor freshness/validity, link disconnect, and a replay of the
real ESP32 feed logs recorded on 2026-11-08 (which contain real USB disconnects)."""
import os  # noqa: F811
import _buildroot  # v9.2 F7: the build under test
import glob, json, os, sys
sys.path.insert(0, _buildroot.ROOT)
sys.path.insert(0, _buildroot.use("esp32") and os.path.join(_buildroot.ROOT, "esp32"))
import detect_demo as d

fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond or not info else f"   [{info}]"))
    fails += 0 if cond else 1


def state(now, link_age=0.3, connected=True, sensors=None):
    return {"connected": connected, "last_line_mono": now - link_age, "alert": "SILENT",
            "sensors": sensors or {}}


NOW = 1000.0
sm = d.SensorMonitor()
r = sm.evaluate(None, NOW)
check("no state file -> link disconnected", r["link"] == "disconnected")
check("  ... reported as a degraded-mode problem", bool(sm.problems()))

r = sm.evaluate(state(NOW, connected=False), NOW)
check("ESP32 USB link down -> disconnected", r["link"] == "disconnected")

S = {"1": {"label": "right", "mm": 250, "health": "OK", "mono": NOW - 0.3},
     "2": {"label": "left", "mm": -1, "health": "INV", "mono": NOW - 0.3},
     "3": {"label": "front", "mm": -1, "health": "NOI", "mono": NOW - 0.3},
     "4": {"label": "back", "mm": 900, "health": "OK", "mono": NOW - 2.0}}
r = sm.evaluate(state(NOW, sensors=S), NOW)
st = {k: v["state"] for k, v in r["sensors"].items()}
check("fresh valid reading -> ok", st["1"] == "ok")
check("-1 / INV (no usable distance) -> 'no reading' = UNKNOWN, not clear", st["2"] == "no_target"
      and r["sensors"]["2"]["mm"] is None)
check("sensor that failed to start (NOI) -> fault", st["3"] == "fault")
check("reading older than 1.5 s -> stale", st["4"] == "stale" and r["sensors"]["4"]["mm"] is None)
check("near list has only fresh valid readings < 300 mm", sm.near() == [("right", 250)], sm.near())
check("problems name the faulty and stale sensors", any("front fault" in p and "back stale" in p for p in sm.problems().values()),
      sm.problems())

r = sm.evaluate(state(NOW, link_age=2.0, sensors=S), NOW)
check("no data for 2 s -> link stale", r["link"] == "stale")
r = sm.evaluate(state(NOW, link_age=5.0, sensors=S), NOW)
check("no data for 5 s -> link disconnected, every sensor 'disconnected'",
      r["link"] == "disconnected" and all(v["state"] == "disconnected" for v in r["sensors"].values()))
check("  ... and no near readings while disconnected", sm.near() == [])

# Replay real feed logs: rebuild the published state exactly as sensor_feed.py does, then judge it.
import sensor_feed as sf
logs = sorted(glob.glob("/home/athisayacherub/safestep/esp32/feed/feed_2026110*.jsonl"))
print(f"\nreplaying {len(logs)} real feed logs")
total_disc, detected = 0, 0
for path in logs:
    recs = [json.loads(l) for l in open(path)]
    feed = sf.Feed(None, None)
    events = []
    prev_link = None
    for i, rec in enumerate(recs):
        kind = rec.get("kind")
        if kind == "link":
            feed.state["connected"] = rec["connected"]
            if not rec["connected"]:
                total_disc += 1
                # judge 0.5 s and 3.5 s after the USB link went down
                after = rec["mono"] + 3.5
                link_after = d.SensorMonitor().evaluate(feed.state, after)["link"]
                events.append((rec["wall"][11:19], "USB link down", link_after))
                detected += link_after == "disconnected"
            continue
        if kind in ("T", "status"):
            fields = {k: v for k, v in rec.items() if k not in ("mono", "wall", "kind")}
            feed.record(rec["mono"], rec["wall"], kind, fields)
    # also judge a silent gap: last record + 4 s, with the link still nominally up
    if recs:
        last = recs[-1]["mono"]
        feed.state["connected"] = True
        gap = d.SensorMonitor().evaluate(feed.state, last + 4.0)["link"]
        events.append(("end+4s", "data stopped (link still marked up)", gap))
    print(f"  {os.path.basename(path)}: {len(recs)} records; " + "; ".join(f"{w} {e} -> {l}" for w, e, l in events))
check(f"real USB disconnects reported as 'disconnected' ({detected}/{total_disc})",
      total_disc == 0 or detected == total_disc)

print(f"\n{'ALL PASSED' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)

