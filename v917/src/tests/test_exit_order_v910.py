#!/usr/bin/env python3
"""Cases for the finding of the independent review of v9.9 (2026-11-15): a player that had already exited was relabelled
"cut ... mute" when mute happened before the playback thread collected the exit; after the protected 1.3 s the filter
counted the failed warning as delivered.
Method (the reviewer's): the real Speaker and real silent stand-in player processes; the playback thread's _watch is held
at a test barrier so that the order "player exits, THEN mute / interruption, THEN the exit is collected" is certain. The
production methods are not replaced: the original _watch runs after the barrier. The real ObstacleFilter reads the report.
No camera, GPU inference, microphone or sound. It imports detect_demo.py, so it needs the Jetson's Python packages.
Run against any build:  SAFESTEP_BUILD=<build folder> python3 test_exit_order_v910.py     (v9.9 FAILS X3-X6)"""
import sys
import threading
import time

import _buildroot as B

B.use()
d = B.load("demo", "detect_demo.py")
fails = 0
PHRASE = "Obstacle ahead. Please pause."
DET = [(520, 120, 800, 719, d.COCO.index("person"), 0.9)]
EXIT = "import sys,time;time.sleep(%s);sys.exit(%s)"
GRACEFUL = "import signal,sys,time;signal.signal(signal.SIGTERM,lambda *a:sys.exit(0));time.sleep(%s)"


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{str(info)[:460]}]"), flush=True)
    fails += 0 if cond else 1


def attempt(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        check(name, False, f"{type(e).__name__}: {e}")


def filter_reads(status):
    """The real filter is given this report for a fresh alert. -> (its decision, failures counted for the track)."""
    flt = d.ObstacleFilter(d.Corridor("0.30,0.70,0.42,0.58,0.45", 1280, 720), min_gap=0)
    now, track = 100.0, None
    for _ in range(50):
        track = flt.update(DET, now)
        now += 0.04
        if track is not None:
            break
    res = flt.delivery(track.id, status, now, attempt=flt.attempt_of(track.id))
    return res, getattr(flt, "_undeliv", {}).get(track.id, 0)


def run(code, action, let_exit, hold_s=0.2, expect_rc=None):
    """One warning. _watch is held at a barrier; meanwhile the player exits by itself (let_exit) or keeps running for
    hold_s; then `action(sp)` happens (mute, an urgent request, nothing); then the original _watch collects the end.
    -> (final status, the player's exit code BEFORE the action, the Speaker)."""
    started, release, got = threading.Event(), threading.Event(), []
    sp = d.Speaker("v", 0, 0, 5.0, cmd_for=lambda text: [sys.executable, "-c", code])
    original = sp._watch

    def held(*args):
        if not started.is_set():                             # only the first playback is held
            started.set()
            if not release.wait(8):
                raise AssertionError("test barrier timed out")
        return original(*args)
    sp._watch = held
    try:
        sp.say(PHRASE, priority=d.PRIO_WARNING, protect_s=1.3, on_result=got.append)
        assert started.wait(3), "the playback did not start"
        if let_exit:
            rc = sp.proc.wait(timeout=5)
            assert expect_rc is None or rc == expect_rc, f"player exit code {rc}, expected {expect_rc}"
        else:
            time.sleep(hold_s)
        rc_before = sp.proc.poll()
        if action:
            action(sp)
        release.set()
        t0 = time.monotonic()
        while not [g for g in got if g != "started"] and time.monotonic() - t0 < 4:
            time.sleep(0.01)
        final = [g for g in got if g != "started"]
        return (final[0] if final else "none"), rc_before, sp
    finally:
        release.set()
        sp.close()
        sp.thread.join(timeout=3)


def mute(sp):
    sp.toggle_mute()


def urgent(sp):
    sp.say("Urgent.", priority=d.PRIO_URGENT, protect_s=1.3)


def cases():
    st, rc, sp = run(EXIT % ("0.15", 1), None, True, expect_rc=1)
    res, n = filter_reads(st)
    check("X1 control: the player fails, no mute -> failed; the filter undoes the alert and counts one failure",
          st.startswith("failed:exit1") and res == "undone" and n == 1, (st, rc, res, n))

    st, rc, sp = run(EXIT % ("3", 1), mute, False)
    res, n = filter_reads(st)
    check("X2 control: mute stops a player that is still RUNNING -> cut ... mute; undone, no failure counted",
          rc is None and st.startswith("cut:") and st.endswith(":mute") and res == "undone" and n == 0, (st, rc, res, n))

    st, rc, sp = run(EXIT % ("0.15", 1), mute, True, expect_rc=1)
    res, n = filter_reads(st)
    check("X3 the player had ALREADY failed (exit 1, early in the phrase), then mute -> still failed; undone, one "
          "failure counted", rc == 1 and st.startswith("failed:exit1") and res == "undone" and n == 1, (st, rc, res, n))

    st, rc, sp = run(EXIT % ("1.4", 1), mute, True, expect_rc=1)
    res, n = filter_reads(st)
    check("X4 the player had ALREADY failed after the protected 1.3 s, then mute -> still failed; the filter does NOT "
          "count it as delivered", rc == 1 and st.startswith("failed:exit1") and res == "undone", (st, rc, res, n))

    st, rc, sp = run(EXIT % ("0.4", 0), mute, True, expect_rc=0)
    res, n = filter_reads(st)
    check("X5 a short clip had ALREADY ended by itself (exit 0), then mute -> completed and delivered, not a cut",
          rc == 0 and st == "completed" and res == "delivered", (st, rc, res, n))

    st, rc, sp = run(EXIT % ("0.15", 1), urgent, True, expect_rc=1)
    check("X6 the player had ALREADY failed, then an urgent warning arrives -> still failed, not 'cut ... interrupt'",
          rc == 1 and st.startswith("failed:exit1"), (st, rc))

    st, rc, sp = run(GRACEFUL % "3", mute, False)
    check("X7 control: a RUNNING player that exits 0 when stopped (as the real one does), muted -> cut ... mute "
          "(the v9.6 behaviour is kept)", rc is None and st.startswith("cut:") and st.endswith(":mute"), (st, rc))

    st, rc, sp = run(GRACEFUL % "3", urgent, False)
    check("X8 control: a RUNNING player interrupted by an urgent warning -> cut ... interrupt",
          rc is None and st.startswith("cut:") and st.endswith(":interrupt"), (st, rc))

    # two playbacks in a row: a cancel recorded for the FIRST process must not label the second one's own failure
    got1, got2 = [], []
    sp = d.Speaker("v", 0, 0, 5.0, cmd_for=lambda text: [sys.executable, "-c",
                                                          (GRACEFUL % "3") if text == "First." else (EXIT % ("0.15", 1))])
    try:
        sp.say("First.", priority=d.PRIO_WARNING, protect_s=1.3, on_result=got1.append)
        t0 = time.monotonic()
        while "started" not in got1 and time.monotonic() - t0 < 2:
            time.sleep(0.01)
        time.sleep(0.2)
        sp.say("Urgent.", priority=d.PRIO_URGENT, protect_s=1.3, on_result=got2.append)   # cancels the first; then fails itself
        t0 = time.monotonic()
        while not [g for g in got2 if g != "started"] and time.monotonic() - t0 < 4:
            time.sleep(0.01)
    finally:
        sp.close()
        sp.thread.join(timeout=3)
    f1 = [g for g in got1 if g != "started"]
    f2 = [g for g in got2 if g != "started"]
    check("X9 control: the first playback is cut by an interruption, the next one fails by itself -> the first says "
          "cut ... interrupt, the second says failed (the earlier cancel does not carry over)",
          bool(f1) and f1[0].endswith(":interrupt") and bool(f2) and f2[0].startswith("failed:exit1"), (got1, got2))


attempt("X cases could not run on this build", cases)
B.finish(fails)
