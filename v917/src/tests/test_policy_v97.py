#!/usr/bin/env python3
"""Cases for the owner's queue-policy decision of 2026-11-15: a playing obstacle warning is finished before another
warning of equal priority starts. No camera, GPU model, microphone or sound: silent Python stand-in players that, like
the real file player, exit 0 when stopped. The stand-in "clip" lasts 2.28 s (the length of the longest warning clip).
Run against any build:  SAFESTEP_BUILD=<build folder> python3 test_policy_v97.py     (v9.6 FAILS Q1, Q2, Q3, Q8)"""
import sys
import time

import _buildroot as B

B.use()
d = B.load("demo", "detect_demo.py")
fails = 0
CLIP = 2.28
GRACEFUL = "import signal,sys,time;signal.signal(signal.SIGTERM,lambda *a:sys.exit(0));time.sleep(%s)"
W1, W2, W3 = "Obstacle on your left. Please pause.", "Obstacle ahead. Please pause.", "Obstacle on your right. Please pause."
keep = getattr(d, "finish_once_started", lambda f: f)


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{str(info)[:460]}]"), flush=True)
    fails += 0 if cond else 1


def attempt(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        check(name, False, f"{type(e).__name__}: {e}")


def final(got):
    return [g[1] for g in got if g[1] != "started"]


def wait_for(pred, timeout):
    t0 = time.monotonic()
    while not pred() and time.monotonic() - t0 < timeout:
        time.sleep(0.01)
    return pred()


def speaker(secs=CLIP):
    return d.Speaker("v", 0, 0, 1.5, cmd_for=lambda text: [sys.executable, "-c", GRACEFUL % secs])   # 1.5 s = the live staleness limit


class Rec:
    """Reports of one request, each with the time since the test's start."""
    def __init__(self, t0):
        self.t0, self.got = t0, []

    def __call__(self, st):
        self.got.append((round(time.monotonic() - self.t0, 2), st))

    def at(self, status):
        return next((t for t, s in self.got if s == status), None)


def two(delay, second_prio=None, second_valid=lambda: True, first_protect=1.3, wait=7.0):
    sp = speaker()
    t0 = time.monotonic()
    a, b = Rec(t0), Rec(t0)
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=first_protect, still_valid=keep(lambda: True), on_result=a)
    wait_for(lambda: a.at("started") is not None, 2.0)
    time.sleep(delay)
    sp.say(W2, priority=d.PRIO_WARNING if second_prio is None else second_prio, protect_s=1.3,
           still_valid=keep(second_valid), on_result=b)
    wait_for(lambda: bool(final(a.got)) and bool(final(b.got)), wait)
    left = sp.proc is not None and sp.proc.poll() is None
    sp.close()
    return a, b, left


def q_cases():
    for name, delay in (("Q1 a second warning arriving 0.30 s into the first (before the old protected 1.3 s)", 0.30),
                        ("Q2 a second warning arriving 1.55 s into the first (after the old protected 1.3 s)", 1.55)):
        a, b, left = two(delay)
        dur = (a.got[-1][0] - a.at("started")) if final(a.got) else 0
        check(name + ": the first plays to its end (completed), then the second starts and completes; nothing lost",
              final(a.got) == ["completed"] and dur >= CLIP - 0.15 and final(b.got) == ["completed"]
              and b.at("started") >= a.got[-1][0] - 0.02 and not left, (a.got, b.got))

    a, b, left = two(0.30)
    check("Q3 the second warning waited about 2 s behind the first (longer than the 1.5 s staleness limit) and is "
          "still spoken, not dropped as stale", "dropped:stale" not in final(b.got) and final(b.got) == ["completed"],
          (a.got, b.got))

    a, b, left = two(0.30, second_valid=lambda: False)
    check("Q4 a waiting warning whose obstruction has gone by the time the first ends is dropped and REPORTED "
          "(not played, not delivered)", final(a.got) == ["completed"] and len(final(b.got)) == 1
          and final(b.got)[0].startswith("dropped") and b.at("started") is None, (a.got, b.got))

    a, b, left = two(0.30, second_prio=d.PRIO_URGENT)
    st = final(a.got)[0] if final(a.got) else "none"
    check("Q5 an URGENT warning still interrupts at once: the first is reported cut (not delivered at 0.3 s), the "
          "urgent one starts within 0.5 s", st.startswith("cut:") and b.at("started") is not None
          and b.at("started") - a.at("started") < 0.9, (a.got, b.got))

    sp = speaker()
    t0 = time.monotonic()
    a = Rec(t0)
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=1.3, still_valid=keep(lambda: True), on_result=a)
    wait_for(lambda: a.at("started") is not None, 2.0)
    time.sleep(0.3)
    sp.toggle_mute()
    wait_for(lambda: bool(final(a.got)), 3.0)
    left = sp.proc is not None and sp.proc.poll() is None
    sp.close()
    check("Q6 mute still stops a playing warning at once; no player left", bool(final(a.got))
          and final(a.got)[0].startswith("cut:") and not left, a.got)

    sp = d.Speaker("v", 0, 0, 1.5, cmd_for=lambda text: [sys.executable, "-c", "import time;time.sleep(60)"])
    sp.max_warn_play_s = 1.0
    t0 = time.monotonic()
    a, b = Rec(t0), Rec(t0)
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=1.3, still_valid=keep(lambda: True), on_result=a)
    wait_for(lambda: a.at("started") is not None, 2.0)
    time.sleep(0.2)
    sp.say(W2, priority=d.PRIO_WARNING, protect_s=1.3, still_valid=keep(lambda: True), on_result=b)
    wait_for(lambda: bool(final(a.got)) and b.at("started") is not None, 5.0)
    sp.close()
    check("Q7 a STUCK first player is still stopped at the playback limit (reported failed); the waiting warning "
          "then starts", bool(final(a.got)) and final(a.got)[0].startswith("failed:stuck")
          and b.at("started") is not None, (a.got, b.got))

    sp = speaker()
    t0 = time.monotonic()
    a, b, c = Rec(t0), Rec(t0), Rec(t0)
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=1.3, still_valid=keep(lambda: True), on_result=a)
    wait_for(lambda: a.at("started") is not None, 2.0)
    time.sleep(0.2)
    sp.say(W2, priority=d.PRIO_WARNING, protect_s=1.3, still_valid=keep(lambda: True), on_result=b)
    time.sleep(0.2)
    sp.say(W3, priority=d.PRIO_WARNING, protect_s=1.3, still_valid=keep(lambda: True), on_result=c)
    wait_for(lambda: all(bool(final(x.got)) for x in (a, b, c)), 10.0)
    sp.close()
    check("Q8 three warnings in a row: each one that starts plays to its end, and every request gets exactly one "
          "final report (the third, which waited through two sentences, may be reported dropped:stale)",
          final(a.got) == ["completed"] and final(b.got) == ["completed"] and len(final(c.got)) == 1
          and final(c.got)[0] in ("completed", "dropped:stale"), (a.got, b.got, c.got))

    sp = speaker()
    t0 = time.monotonic()
    a, b = Rec(t0), Rec(t0)
    sp.say("Voice on. SafeStep is not fully working: camera.", priority=d.PRIO_WARNING, on_result=a)   # not an obstacle warning
    wait_for(lambda: a.at("started") is not None, 2.0)
    time.sleep(0.3)
    sp.say(W2, priority=d.PRIO_WARNING, protect_s=1.3, still_valid=keep(lambda: True), on_result=b)
    wait_for(lambda: b.at("started") is not None, 3.0)
    sp.close()
    check("Q9 unchanged: an obstacle warning still interrupts an equal-priority message that is NOT an obstacle "
          "warning (no protected part)", b.at("started") is not None and b.at("started") - a.at("started") < 0.9
          and bool(final(a.got)) and final(a.got)[0].startswith("cut:"), (a.got, b.got))


attempt("Q cases could not run on this build", q_cases)
B.finish(fails)
