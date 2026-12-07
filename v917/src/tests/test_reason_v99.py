#!/usr/bin/env python3
"""Cases for the finding of the independent review of v9.8 (2026-11-15): whether a withdrawn warning counts as a failed
delivery attempt was decided from the speaker's mute state when the report was READ, not from why the playback ended.
T  the reviewer's four delayed-report cases, with the report carrying the reason, plus a cleared-queue case and controls.
   Like the reviewer's check they run the real ObstacleFilter and the real main-loop delivery expression (taken from
   the source by AST) with the speaker state at reading time set explicitly.
W  the real Speaker (silent stand-in players that exit 0 when stopped, like the real one): the reason is recorded when
   the playback is ended and is in the report.
No camera, GPU inference, microphone or sound. It imports detect_demo.py, so it needs the Jetson's Python packages.
Run against any build:  SAFESTEP_BUILD=<build folder> python3 test_reason_v99.py     (v9.8 FAILS T2, T4, T5, W1-W4, W8)"""
import ast
import sys
import time
from types import SimpleNamespace

import _buildroot as B

B.use()
d = B.load("demo", "detect_demo.py")
fails = 0
DET = [(520, 120, 800, 719, d.COCO.index("person"), 0.9)]
GRACEFUL = "import signal,sys,time;signal.signal(signal.SIGTERM,lambda *a:sys.exit(0));time.sleep(%s)"
W1, W2 = "Obstacle on your left. Please pause.", "Obstacle ahead. Please pause."

_tree = ast.parse(open(B.ROOT + "/detect_demo.py").read())
_call = next(n.value for n in ast.walk(_tree) if isinstance(n, ast.Assign)
             and any(isinstance(t, ast.Name) and t.id == "a_res" for t in n.targets)
             and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Attribute) and n.value.func.attr == "delivery")
MAIN_LOOP_CALL = compile(ast.Expression(body=_call), B.ROOT + "/detect_demo.py", "eval")


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{str(info)[:460]}]"), flush=True)
    fails += 0 if cond else 1


def attempt(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        check(name, False, f"{type(e).__name__}: {e}")


def scenario(status, muted_when_read, times=3):
    """The object stays in the path. `times` reports with this status are read by the real main-loop call while the
    speaker is in the given state. -> (waits until each next alert, failures counted for the track)."""
    flt = d.ObstacleFilter(d.Corridor("0.30,0.70,0.42,0.58,0.45", 1280, 720), min_gap=0)
    now = [100.0]

    def next_alert():
        start = now[0]
        for _ in range(400):
            t = flt.update(DET, now[0])
            now[0] += 0.04
            if t:
                return t, round(now[0] - start, 2)
        return None, None
    track, _ = next_alert()
    waits = []
    for _ in range(times):
        eval(MAIN_LOOP_CALL, dict(flt=flt, a_tid=track.id, a_att=flt.attempt_of(track.id), a_st=status, mono=now[0],
                                  speaker=SimpleNamespace(enabled=True, muted=muted_when_read)))
        nxt, wait = next_alert()
        waits.append(wait)
        if nxt is None:
            break
        track = nxt
    return waits, getattr(flt, "_undeliv", {}).get(track.id, 0)


def backs_off(waits):
    return waits[-1] is not None and waits[-1] >= 9.0


def t_cases():
    for name, status, muted, expect in (
            ("T1 control: mute cuts, read while still muted -> no back-off", "cut:0.30:1.30:mute", True, False),
            ("T2 mute cuts, read AFTER the voice is back on -> no back-off", "cut:0.30:1.30:mute", False, False),
            ("T3 control: genuine player failures, read while the voice is on -> back-off kept", "failed:exit1:0.10", False, True),
            ("T4 genuine player failures, read while muted -> they still count: back-off", "failed:exit1:0.10", True, True),
            ("T5 queued warning cleared by mute, read after the voice is back on -> no back-off", "dropped:cleared:mute", False, False),
            ("T6 control: cut by an urgent interruption, three times -> counted as before: back-off", "cut:0.30:1.30:interrupt", False, True),
            ("T7 control: a cut report WITHOUT a reason (older format) is not exempt: back-off", "cut:0.30:1.30", False, True)):
        waits, n = scenario(status, muted)
        check(name, backs_off(waits) == expect, (status, "muted when read:", muted, "waits:", waits, "failures counted:", n))
    waits, n = scenario("cut:1.50:1.30:mute", False, times=1)
    check("T8 control: muted AFTER the protected part (played 1.50 of 1.30 needed) -> delivered, not alerted again",
          waits == [None], (waits, n))


def speaker(secs="3"):
    return d.Speaker("v", 0, 0, 5.0, cmd_for=lambda text: [sys.executable, "-c", GRACEFUL % secs])


def final(got):
    return [g for g in got if g != "started"]


def wait_for(pred, timeout):
    t0 = time.monotonic()
    while not pred() and time.monotonic() - t0 < timeout:
        time.sleep(0.01)
    return pred()


def w_cases():
    sp, got = speaker(), []
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=1.3, on_result=got.append)
    wait_for(lambda: "started" in got, 2.0)
    time.sleep(0.3)
    sp.toggle_mute()
    sp.toggle_mute()                                         # the voice is back on before anyone has read the report
    wait_for(lambda: bool(final(got)), 3.0)
    st = final(got)[0] if final(got) else "none"
    sp.close()
    check("W1 real Speaker: muted 0.3 s into a warning and unmuted at once -> the report says cut ... mute",
          st.startswith("cut:") and st.endswith(":mute"), (got, "muted now:", sp.muted))
    waits, n = scenario(st, False)
    check("W2 that real report, read by the main loop with the voice on, three times -> no back-off",
          st.startswith("cut:") and not backs_off(waits), (st, waits, n))

    sp, g1, g2 = speaker(), [], []
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=1.3, on_result=g1.append)
    wait_for(lambda: "started" in g1, 2.0)
    time.sleep(0.3)
    sp.say("Urgent.", priority=d.PRIO_URGENT, protect_s=1.3, on_result=g2.append)
    wait_for(lambda: bool(final(g1)) and "started" in g2, 3.0)
    st = final(g1)[0] if final(g1) else "none"
    sp.close()
    check("W3 real Speaker: interrupted by an urgent warning -> the report says cut ... interrupt; the urgent one starts",
          st.startswith("cut:") and st.endswith(":interrupt") and "started" in g2, (g1, g2))

    sp, g1, g2 = speaker(), [], []
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=1.3, on_result=g1.append)
    wait_for(lambda: "started" in g1, 2.0)
    sp.say(W2, priority=d.PRIO_WARNING, protect_s=1.3, on_result=g2.append)     # waits in the queue
    time.sleep(0.3)
    sp.toggle_mute()
    wait_for(lambda: bool(g2), 3.0)
    sp.close()
    check("W4 real Speaker: a QUEUED warning cleared by mute -> the report says dropped:cleared:mute",
          g2 == ["dropped:cleared:mute"], (g1, g2))

    sp, got, valid = speaker(), [], [True]
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=0.3, still_valid=lambda: valid[0], on_result=got.append)
    wait_for(lambda: "started" in got, 2.0)
    time.sleep(0.3)
    valid[0] = False
    wait_for(lambda: bool(final(got)), 4.0)
    st = final(got)[0] if final(got) else "none"
    sp.close()
    p = st.split(":")
    check("W5 the first three fields are unchanged (cut:<played>:<needed>), so the delivery rule reads them as before",
          p[0] == "cut" and len(p) >= 3 and float(p[1]) >= float(p[2]) > 0, got)

    sp, got = speaker("0.4"), []
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=1.3, on_result=got.append)
    wait_for(lambda: bool(final(got)), 3.0)
    sp.close()
    check("W6 control: a clip that ends by itself is reported completed", got == ["started", "completed"], got)

    sp = d.Speaker("v", 0, 0, 5.0, cmd_for=lambda text: ["sh", "-c", "sleep 0.15; exit 1"])
    got = []
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=1.3, on_result=got.append)
    wait_for(lambda: bool(final(got)), 3.0)
    sp.toggle_mute()                                         # muted only AFTER the player had failed
    st = final(got)[0] if final(got) else "none"
    sp.close()
    check("W7 control: a genuine player failure is reported failed, also when the voice is muted right afterwards",
          st.startswith("failed:exit"), got)
    waits, n = scenario(st, True)
    check("W8 that real failure report, read while muted, three times -> counted: back-off", backs_off(waits), (st, waits, n))


for name, fn in (("T delayed-report cases", t_cases), ("W Speaker cases", w_cases)):
    attempt(name + " could not run on this build", fn)
B.finish(fails)
