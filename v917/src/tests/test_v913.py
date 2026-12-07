#!/usr/bin/env python3
"""Cases for the six changes of v9.13, one group per change. No camera, GPU inference, microphone or sound: synthetic
proposals and timestamps, the real Speaker with silent stand-in players (which exit 0 when stopped, like the real one).
It imports detect_demo.py, so it needs the Jetson's Python packages.
Run against any build:  SAFESTEP_BUILD=<build folder> python3 test_v913.py
(v9.12 FAILS C1a-c, C2a, C3a, C3b, C4a, C4b, C4h, C5a, C6a; the first v9.13 build, kept as dev_v913a, FAILS C4g and C4h)"""
import os
import sys
import time

import _buildroot as B

B.use()
import hazard_layer as hl  # noqa: E402

d = B.load("demo", "detect_demo.py")
fails = 0
W, H = 1280, 720
GRACEFUL = "import signal,sys,time;signal.signal(signal.SIGTERM,lambda *a:sys.exit(0));time.sleep(%s)"


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{str(info)[:480]}]"), flush=True)
    fails += 0 if cond else 1


def attempt(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        check(name, False, f"{type(e).__name__}: {e}")


def speaker(secs="2.3", max_age=1.5):
    return d.Speaker("v", 0, 0, max_age, cmd_for=lambda text: [sys.executable, "-c", GRACEFUL % secs])


def final(got):
    return [g for g in got if g != "started"]


def wait_for(pred, timeout):
    t0 = time.monotonic()
    while not pred() and time.monotonic() - t0 < timeout:
        time.sleep(0.01)
    return pred()


def layer(corridor=True):
    cor = d.Corridor("0.30,0.70,0.42,0.58,0.45", W, H) if corridor else None
    return hl.HazardShadow(W, H, corridor=cor, min_overlap=0.25, min_height_frac=0.08) if corridor else hl.HazardShadow(W, H)


def feed(h, maps, voice=lambda i: True, report="completed"):
    """One update per depth map; spoken decisions are reported (`report`) on the next map. -> [(i, kind, box, delivery)]."""
    out, due = [], []
    for i, (t, props) in enumerate(maps):
        h.set_speech(True, bool(voice(i)), t)
        for pid, aid in due:
            h.ack(pid, report, aid) if aid is not None else h.ack(pid, report)
        due = []
        for dd in h.update(t, (0, 0), (0, 0), [], None, dict(seq=i, t_cap=t - .01, shift=(0, 0), props=props, info={}), "ok"):
            out.append((i, dd["kind"], dd["box"], dd.get("delivery")))
            if dd.get("delivery") == "pending":
                due.append((dd["ptrack"], dd.get("attempt")))
    return out


# ================================================================== C1 started sensor / existing-filter warnings finish
def c1():
    src = open(os.path.join(B.ROOT, "detect_demo.py")).read()
    i = src.find("flt.is_active(tid)")
    j = src.find("sensor_still(sensors, k)")
    check("C1a the existing filter's warning call opts in to 'finish once started'",
          i > 0 and "finish_once_started(" in src[i - 60:i], src[i - 90:i + 20])
    check("C1b the sensor warning call opts in to 'finish once started'",
          j > 0 and "finish_once_started(" in src[j - 60:j], src[j - 90:j + 20])
    fin = getattr(d, "finish_once_started", lambda f: f)
    # the live sequence of 2026-11-22 18:53: a finger in front of a sensor for 0.4 s, phrase of 2.3 s
    near = [True]
    sp, got = speaker(), []
    st_fn = (lambda: near[0])
    if "finish_once_started(" in src[j - 60:j]:              # use the build's own way of calling it
        st_fn = fin(st_fn)
    sp.say("Very close, front sensor.", priority=d.PRIO_URGENT, still_valid=st_fn, on_result=got.append)
    wait_for(lambda: "started" in got, 2.0)
    time.sleep(0.4)
    near[0] = False
    wait_for(lambda: bool(final(got)), 5.0)
    sp.close()
    check("C1c a sensor warning that has started plays to its end although the reading is gone after 0.4 s",
          got == ["started", "completed"], got)
    for name, act, want in (("C1d mute still stops it at once", "mute", ":mute"),
                            ("C1e an explicit stop still stops it", "stop", ":stop")):
        sp, got = speaker(), []
        sp.say("Very close, front sensor.", priority=d.PRIO_URGENT, still_valid=fin(lambda: True), on_result=got.append)
        wait_for(lambda: "started" in got, 2.0)
        time.sleep(0.3)
        sp.toggle_mute() if act == "mute" else sp.stop()
        wait_for(lambda: bool(final(got)), 3.0)
        sp.close()
        check(name, bool(final(got)) and final(got)[0].startswith("cut:") and final(got)[0].endswith(want), got)
    sp, g1, g2 = speaker(), [], []
    sp.say("Obstacle on your right. Please pause.", priority=d.PRIO_WARNING, protect_s=1.3, still_valid=fin(lambda: True),
           on_result=g1.append)
    wait_for(lambda: "started" in g1, 2.0)
    time.sleep(0.3)
    sp.say("Urgent.", priority=d.PRIO_URGENT, protect_s=1.3, on_result=g2.append)
    wait_for(lambda: "started" in g2, 3.0)
    sp.close()
    check("C1f an urgent warning still interrupts a started existing-filter warning",
          "started" in g2 and bool(final(g1)) and final(g1)[0].endswith(":interrupt"), (g1, g2))
    sp, got = d.Speaker("v", 0, 0, 1.5, cmd_for=lambda text: [sys.executable, "-c", "import time;time.sleep(60)"]), []
    sp.max_warn_play_s = 0.8
    sp.say("Very close, front sensor.", priority=d.PRIO_URGENT, still_valid=fin(lambda: True), on_result=got.append)
    wait_for(lambda: bool(final(got)), 4.0)
    sp.close()
    check("C1g the playback limit still applies", bool(final(got)) and final(got)[0].startswith("failed:stuck"), got)
    sp, g0, g1 = speaker("0.8"), [], []
    sp.say("Obstacle ahead. Please pause.", priority=d.PRIO_URGENT, on_result=g0.append)
    time.sleep(0.1)
    sp.say("Very close, front sensor.", priority=d.PRIO_URGENT, still_valid=fin(lambda: False), on_result=g1.append)
    wait_for(lambda: bool(g1), 4.0)
    sp.close()
    check("C1h a QUEUED sensor warning whose reading has gone before it starts is still dropped, never played",
          bool(g1) and g1[0].startswith("dropped") and "started" not in g1, g1)


# ================================================================== C2 an unspoken alert covers nothing
def c2():
    box = [700, 430, 900, 719]

    def run(result):
        h = hl.HazardShadow(W, H)
        ev = []
        for i in range(40):
            t = 100.0 + i * 0.25
            h.set_speech(True, i >= 6, t)                     # the voice is off during the first 1.5 s
            alert = dict(id=14, label="obstacle (no label)", box=box, attempt=1) if i == 1 else None
            base = [dict(id=14, label="obstacle (no label)", box=box, inside=True, alerted=(i >= 1 and result == "delivered"),
                         decision="")] if i <= 3 else []    # the filter's own track is gone when the layer's is confirmed
            if i == 2:
                h.baseline_delivery(14, result, t, attempt=1)
            props = [dict(box=box, z=2.1, in_path=True)] if i >= 5 else []
            for dd in h.update(t, (0, 0), (0, 0), base, alert, dict(seq=i, t_cap=t - .01, shift=(0, 0), props=props, info={}), "ok"):
                ev.append((i, dd["kind"], dd.get("delivery")))
                if dd.get("delivery") == "pending":
                    h.ack(dd["ptrack"], "completed", dd.get("attempt"))
        return ev
    ev = run("unspoken")
    check("C2a the filter alerted this place while the voice was off (never spoken); the hazard layer's track for the "
          "same place, confirmed 2 s later, IS decided and spoken", any(e[2] == "pending" for e in ev), ev)
    ev = run("delivered")
    check("C2b control: the filter's alert WAS delivered -> the layer's track is covered, no second warning",
          not ev, ev)


# ================================================================== C3 status speech does not hold an obstacle warning
def c3():
    def race(status_prio):
        sp = speaker("3.9", max_age=1.5)                     # the "not fully working" sentence lasts 3.94 s
        a, b = [], []
        t0 = time.monotonic()
        sp.say("Voice on. SafeStep is not fully working: distance sensors.", priority=status_prio, on_result=a.append)
        wait_for(lambda: "started" in a, 2.0)
        cur = sp.current_prio
        sp.current_prio = None                               # the instant in which say() cannot see what is playing
        sp.say("Obstacle ahead. Please pause.", priority=d.PRIO_WARNING, protect_s=1.3, on_result=lambda s: b.append(
            (round(time.monotonic() - t0, 2), s)))
        sp.current_prio = cur
        wait_for(lambda: bool(b), 6.0)
        sp.close()
        return a, b
    a, b = race(d.PRIO_WARNING)
    check("C3a an obstacle warning that arrives in the instant a long status sentence is being started (so say() "
          "cannot interrupt it) starts within 1 s instead of waiting 3.9 s and expiring",
          bool(b) and b[0][1] == "started" and b[0][0] <= 1.0, (a, b))
    a, b = race(d.PRIO_STATUS)
    check("C3b the same with an ordinary status message", bool(b) and b[0][1] == "started" and b[0][0] <= 1.0, (a, b))
    sp, a, b = speaker("2.3"), [], []
    sp.say("Obstacle on your left. Please pause.", priority=d.PRIO_WARNING, protect_s=1.3, on_result=a.append)
    wait_for(lambda: "started" in a, 2.0)
    time.sleep(0.2)
    sp.say("Obstacle ahead. Please pause.", priority=d.PRIO_WARNING, protect_s=1.3, on_result=b.append)
    wait_for(lambda: bool(final(a)) and bool(final(b)), 7.0)
    sp.close()
    check("C3c control: a playing OBSTACLE warning is still finished before an equal-priority one (v9.7)",
          final(a) == ["completed"] and final(b) == ["completed"], (a, b))
    sp, a, b = speaker("2.3"), [], []
    sp.say("Camera disconnected", priority=d.PRIO_URGENT, on_result=a.append)
    wait_for(lambda: "started" in a, 2.0)
    time.sleep(0.2)
    sp.say("Obstacle ahead. Please pause.", priority=d.PRIO_WARNING, protect_s=1.3, on_result=b.append)
    wait_for(lambda: bool(final(a)), 4.0)
    sp.close()
    check("C3d control: an URGENT system message is not cut by an ordinary obstacle warning", final(a) == ["completed"], (a, b))


# ================================================================== C4 fragments of a warned identity
FAR = [513, 56, 768, 369]                                   # the far furniture of round G (rel. depth 5.4)


def c4():
    def run(pieces_after, n_after=40):
        h = hl.HazardShadow(W, H)
        # seen and warned, then still seen for 15 s (so the 10 s "just warned here" cover of v9.1 no longer applies)
        maps = [(100.0 + i * 0.25, [dict(box=FAR, z=5.4, in_path=True)]) for i in range(60)]
        maps += [(115.0 + i * 0.25, []) for i in range(8)]                     # hidden (someone in front): it drops out
        maps += [(117.0 + i * 0.25, pieces_after) for i in range(n_after)]     # what is seen of it afterwards
        return h, feed(h, maps)
    h, ev = run([dict(box=[632, 211, 760, 370], z=4.84, in_path=True), dict(box=[517, 175, 598, 357], z=5.15, in_path=True)])
    check("C4a the live case of round G: a warned far object is hidden, then two FRAGMENTS of it are seen (other "
          "outlines, same place and depth) -> no second warning", len(ev) == 1, (ev, h.ids))
    h, ev = run([dict(box=[560, 150, 700, 369], z=5.3, in_path=True)], n_after=60)
    check("C4b the same with one fragment, seen for 15 s -> still one warning", len(ev) == 1, (ev, h.ids))
    h, ev = run([dict(box=[600, 300, 700, 470], z=3.6, in_path=True)])
    check("C4c control: a NEARER object in front of that place (depth 3.6 against 5.4) IS a new obstacle: warned",
          len(ev) == 2, (ev, h.ids))
    h, ev = run([dict(box=[580, 250, 700, 460], z=5.2, in_path=True)])
    check("C4d control: something at about the same depth but standing LOWER (its base 90 px below the old one, i.e. "
          "on the floor in front) IS a new obstacle: warned", len(ev) == 2, (ev, h.ids))
    h, ev = run([dict(box=[900, 150, 1040, 369], z=5.3, in_path=True)])
    check("C4e control: the same depth but ELSEWHERE (outside the old extent) IS a new obstacle: warned", len(ev) == 2, (ev, h.ids))
    # A GENUINELY NEW object placed against the warned one: same depth, inside its extent, not lower - while the warned
    # object itself is still seen whole. (The first v9.13 fragment rule swallowed it: documented gap P2b.)
    adj = dict(box=[540, 200, 640, 369], z=5.3, in_path=True)
    h = hl.HazardShadow(W, H)
    maps = [(100.0 + i * 0.25, [dict(box=FAR, z=5.4, in_path=True)]) for i in range(60)]
    maps += [(115.0 + i * 0.25, [dict(box=FAR, z=5.4, in_path=True), adj]) for i in range(40)]
    ev = feed(h, maps)
    check("C4g a NEW object appears against the warned one (its depth, inside its extent, not lower) while the warned "
          "one is still seen whole -> the new object gets its own first warning",
          len(ev) == 2 and ev[1][2] == adj["box"], (ev, h.ids))
    h = hl.HazardShadow(W, H)
    maps = [(100.0 + i * 0.25, [dict(box=FAR, z=5.4, in_path=True)]) for i in range(60)]
    maps += [(115.0 + i * 0.25, []) for i in range(8)]                                    # hidden, drops out
    maps += [(117.0 + i * 0.25, [dict(box=[632, 211, 760, 370], z=4.84, in_path=True)]) for i in range(20)]   # a fragment
    maps += [(122.0 + i * 0.25, [dict(box=FAR, z=5.4, in_path=True), adj]) for i in range(40)]   # whole again + new object
    ev = feed(h, maps)
    check("C4h both in one run: the warned object is hidden and seen as a fragment (no second warning), then it is "
          "whole again and a new object stands against it -> exactly one more warning, for the new object",
          len(ev) == 2 and ev[1][2] == adj["box"], (ev, h.ids))
    h = hl.HazardShadow(W, H)
    maps = [(100.0 + i * 0.25, [dict(box=FAR, z=5.4, in_path=True)]) for i in range(60)]
    maps += [(115.0 + i * 0.25, []) for i in range(8)]
    maps += [(117.0 + i * 0.25, [dict(box=[632, 211, 760, 370], z=4.84, in_path=True)]) for i in range(40)]
    ev = feed(h, maps, voice=lambda i: i >= 68)             # the first decision was made while MUTED: never spoken
    check("C4f control: the identity was only decided while muted (never spoken) -> its fragment is NOT swallowed: "
          "a warning is spoken", any(e[3] == "pending" for e in ev), ev)


# ================================================================== C5 the edge of the route
def edge_series(widths, x0=383, y1=270, y2=720, z=2.5, dt=0.25):
    return [(100.0 + i * dt, [dict(box=[x0, y1, x0 + w, y2], z=z, in_path=True)]) for i, w in enumerate(widths)]


def c5():
    # Route at the bottom row: x 384..896 (512 px); 25 % = 128 px. The live TV stand: 61-153 px, median about 100.
    # (as live: an outline of 150 px or more on about one map in ten; live it passed the one-map rule on 0-12 % of the maps)
    stand = [90, 100, 110, 150, 95, 80, 100, 61, 120, 100, 90, 105, 70, 110, 153, 100, 95, 88, 100, 104] * 4
    h = layer()
    ev = feed(h, edge_series(stand))
    check("C5a side furniture OUTSIDE the walking space (outline 61-150 px, median 100 = 20 % of the route): never "
          "decided, in 20 s", not ev and h.ids["born"] == 0, (ev, h.ids))
    corner = [150, 140, 160, 120, 155, 150, 165, 118, 150, 145] * 6      # median 150 px = 29 %; under 25 % now and then
    h = layer()
    ev = feed(h, edge_series(corner))
    check("C5b a corner PROTRUDING into the route (median 29 %, dips to 23 %): decided once, within 1.5 s, and it "
          "stays one identity", len(ev) == 1 and ev[0][0] <= 6 and h.ids["born"] == 1 and h.ids["died"] == 0, (ev, h.ids))
    h = layer()
    ev = feed(h, [(100.0 + i * 0.25, [dict(box=[560, 300, 720, 560], z=3.0, in_path=True)]) for i in range(20)])
    check("C5c control: an object in the MIDDLE of the route is decided as quickly as before (third depth map)",
          len(ev) == 1 and ev[0][0] <= 3, ev)
    h = layer()
    ev = feed(h, [(100.0 + i * 0.25, [dict(box=[390, 200, 760, 719], z=2.0, in_path=True)]) for i in range(20)])
    check("C5d control: something that blocks most of the route (72 %) from the side is decided without the wait",
          len(ev) == 1 and ev[0][0] <= 3, ev)
    grow = [100] * 16 + [150] * 24                             # furniture that is then pushed into the route
    h = layer()
    ev = feed(h, edge_series(grow))
    check("C5e an edge object that MOVES INTO the route (20 % -> 29 %) is decided, within 3 s of the change",
          len(ev) == 1 and 16 <= ev[0][0] <= 28, ev)


# ================================================================== C6 urgency only from the same identity
def c6():
    far = dict(box=[517, 175, 598, 357], z=5.15, in_path=True)
    near = dict(box=[571, 244, 618, 454], z=3.86, in_path=True)          # round G 19:12:31: another, nearer thing
    h = hl.HazardShadow(W, H)
    maps = [(100.0 + i * 0.25, [far]) for i in range(8)] + [(102.0 + i * 0.25, [far, near]) for i in range(30)]
    ev = feed(h, maps)
    kinds = [e[1] for e in ev]
    check("C6a a nearer obstruction appears at the bearing of ANOTHER one that was warned: it gets a first warning, "
          "not an urgent one", kinds == ["new", "new"], ev)
    one = [(100.0 + i * 0.25, [dict(box=[560, 300, 720, 560], z=(4.0 if i < 24 else max(2.6, 4.0 - 0.1 * (i - 23))),
                                    in_path=True)]) for i in range(70)]
    h = hl.HazardShadow(W, H)
    ev = feed(h, one)
    check("C6b control: the SAME obstruction comes clearly nearer than when it was warned (4.0 -> 2.6) -> urgent",
          [e[1] for e in ev][:2] == ["new", "urgent"], ev)


for name, fn in (("C1 finish", c1), ("C2 unspoken", c2), ("C3 status", c3), ("C4 fragments", c4), ("C5 route edge", c5),
                 ("C6 urgency", c6)):
    attempt(name + " cases could not run on this build", fn)
B.finish(fails)
