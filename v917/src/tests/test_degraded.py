#!/usr/bin/env python3
"""Replay the LIVE ESP32 unplug/replug sequence of 2026-11-12 11:14-11:16 (feed log) through the fixed
sensor feed state logic, SensorMonitor and DegradedManager, at the demo's ~14 fps, and check what would
be spoken. Live (before the fix) the warning repeated ~every 3 s and "working again" was never heard."""
import os  # noqa: F811
import _buildroot  # v9.2 F7: the build under test
import glob, json, os, sys
sys.path.insert(0, _buildroot.ROOT)
sys.path.insert(0, _buildroot.use("esp32") and os.path.join(_buildroot.ROOT, "esp32"))
import detect_demo as d
import sensor_feed as sf

fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond or not info else f"   [{info}]"))
    fails += 0 if cond else 1


class FakeSpeaker:
    def __init__(self):
        self.said = []

    def say(self, text, priority=0, still_valid=lambda: True):
        self.said.append((round(NOW[0], 2), text))


NOW = [0.0]
log = [p for p in glob.glob("/home/athisayacherub/safestep/esp32/feed/feed_20261112-*.jsonl")
       if any('"link"' in l for l in open(p))]
def _replugged(p):                   # v7.5: needs an unplug, and the LAST link event "connected" (a newer
    states = []                       # log that ends unplugged became the largest on 2026-11-12 and broke it)
    for l in open(p):
        try:
            r = json.loads(l)
        except ValueError:
            continue
        if r.get("kind") == "link":
            states.append(bool(r.get("connected")))
    return bool(states) and (False in states) and states[-1]
# v7.5: pinned to the log this test was written for (unplug/replug test around 11:15 on 2026-11-12)
_pin = "/home/athisayacherub/safestep/esp32/feed/feed_20261112-104212.jsonl"
log = _pin if os.path.exists(_pin) else max([p for p in log if _replugged(p)], key=os.path.getsize)
recs = []
for l in open(log):                  # v7.5: skip a line cut off at power-off (crashed the test on 2026-11-13)
    try:
        recs.append(json.loads(l))
    except ValueError:
        pass
first_link = next(r for r in recs if r.get("kind") == "link" and not r["connected"] and r["wall"] >= "2026-11-12T11:14")
t0 = first_link["mono"] - 20
t_end = t0 + 140
before = [r for r in recs if r["mono"] < t0 - 30 and r.get("kind") == "link"]
recs = [r for r in recs if t0 - 30 <= r["mono"] <= t_end]
print(f"log {os.path.basename(log)}: {len(recs)} records from {recs[0]['wall'][11:19]}")

feed = sf.Feed(None, None)
feed.state["connected"] = before[-1]["connected"] if before else True   # true link state at replay start
sm = d.SensorMonitor(read_every_s=0)
sp = FakeSpeaker()
dm = d.DegradedManager(sp, log=lambda s: None)
links = []
i = 0
t = t0
while t <= t_end:
    while i < len(recs) and recs[i]["mono"] <= t:
        r = recs[i]
        if r["kind"] == "link":
            if r["connected"] != feed.state["connected"]:              # a real transition
                links.append((round(r["mono"] - t0, 1), "plugged" if r["connected"] else "unplugged"))
            feed.state["connected"] = r["connected"]
            if r["connected"]:
                feed.synced = False
        elif r["kind"] in ("T", "status", "H", "B", "connect_noise", "bad", "info"):
            fields = {k: v for k, v in r.items() if k not in ("mono", "wall", "kind")}
            if r["kind"] in ("T", "status", "H", "B"):
                feed.record(r["mono"], r["wall"], r["kind"], fields)
        i += 1
    NOW[0] = t - t0
    sm.evaluate(feed.state, t)
    dm.update(t, sm.problems())
    t += 0.07
print("link events (s from start):", links)
print("would be spoken:", sp.said)
warn = [s for s in sp.said if s[1].startswith("Warning")]
again = [s for s in sp.said if "working again" in s[1]]
n_unplug = sum(1 for _, e in links if e == "unplugged")
check(f"at most one warning per unplug ({len(warn)} warnings for {n_unplug} unplugs; live before fix: ~15)",
      1 <= len(warn) <= n_unplug)
check("'Distance sensors working again' is spoken after the final recovery", bool(again) and again[-1][0] > warn[-1][0])
check("no warning repeats within 3 s", all(b[0] - a[0] >= 3 for a, b in zip(warn, warn[1:])), warn)
first_unplug = next(tt for tt, e in links if e == "unplugged")
check(f"first warning within 1 s of the first unplug ({warn[0][0] - first_unplug:.2f} s)", warn[0][0] - first_unplug <= 1.0)
check("final state: no active problems", dm.active == {}, dm.active)

print(f"\n{'ALL PASSED' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)

