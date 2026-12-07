#!/usr/bin/env python3
"""Cases for the three changes of v9.15 (findings of the independent review of v9.14), one group per change, each with
controls for what must NOT change. No camera, GPU inference, microphone or sound: synthetic proposals / sensor states
and timestamps, the real Speaker with silent stand-in players, the real hazard layer, and the sensor-speech block
taken unchanged out of the real main() (the reviewer's method).
Run against any build:  SAFESTEP_BUILD=<build folder> python3 test_v915.py
v9.14 FAILS the cases of the three defects: S1, S2, S5, S6a, S7; T3, T4, T5, T6, T11, T12; Q1, Q3a, Q4.
On v9.14 several CONTROLS fail as well - not because the control's rule was wrong there, but because the defect
under test breaks their set-up (S3, S4, S6b, S8 follow S1/S2/S6a in one run; T7, T8, T10 contain a moving object,
which v9.14 splits; Q2, Q3b and Q3c queue more than two warnings, which v9.14 lets expire before the rule under
test is reached). Controls that pass on both builds: S5b, S9, T1, T2, T9. Result: v9.14 5 pass / 24 fail, v9.15 29 / 0."""
import ast
import os
import sys
import time
import types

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


def speaker(secs="2.2", max_age=1.5):
    return d.Speaker("v", 0, 0, max_age, cmd_for=lambda text: [sys.executable, "-c", GRACEFUL % secs])


def wait_for(pred, timeout):
    t0 = time.monotonic()
    while not pred() and time.monotonic() - t0 < timeout:
        time.sleep(0.01)
    return pred()


# ================================================================== S: sensor warning timers follow delivery
_tree = ast.parse(open(os.path.join(B.ROOT, "detect_demo.py")).read())
_main = next(x for x in _tree.body if isinstance(x, ast.FunctionDef) and x.name == "main")
_block = next(x for x in ast.walk(_main) if isinstance(x, ast.If)
              and ast.unparse(x.test) == "sensors is not None and args.sensor_voice")
_code = compile(ast.Module(body=[_block], type_ignores=[]), "sensor block of main()", "exec")


class Sensors:
    def __init__(self):
        self.wet, self.close = False, []

    def water(self):
        return self.wet

    def near(self):
        return self.close


class Bench:
    """The real sensor block of main() driven with a synthetic clock; the real Speaker with a silent player."""

    def __init__(self, secs="0.08", fail=False):
        self.s = Sensors()
        self.sp = speaker(secs)
        if fail:
            self.sp.cmd_for = lambda text: ["/nonexistent/safestep-silent-player"]
        self.ns = dict(d.__dict__)
        self.ns.update(args=types.SimpleNamespace(sensor_voice=True), sensors=self.s, speaker=self.sp,
                       sensor_near_said={})

    def step(self, t, settle=0.0):
        n0 = self.sp.seq
        self.ns["mono"] = t
        exec(_code, self.ns)
        if settle:
            time.sleep(settle)
        return self.sp.seq - n0                      # phrases put into the speech queue by this step

    def close(self):
        self.sp.close()


def s_group():
    b = Bench()
    try:
        b.s.wet = True
        b.sp.muted = True
        n_off = sum(b.step(100 + 0.1 * i) for i in range(20))          # 2 s wet with the voice off
        b.sp.muted = False
        check("S1 probe wet while the voice is off: nothing requested; requested on the first step after the voice "
              "comes on (v9.14: up to 10 s later)", n_off == 0 and b.step(102.1, 0.2) == 1, n_off)
        n = sum(b.step(102.2 + 0.1 * i) for i in range(95))            # the next 9.5 s, still wet, delivered
        check("S3 control: a DELIVERED water warning is not repeated within its 10 s interval (no flood)", n == 0, n)
        check("S4 control: it is repeated after the interval while the probe stays wet", b.step(112.2, 0.2) == 1)
        b.s.wet = False
        b.step(113.0)
        b.s.wet = True
        check("S5 the probe goes dry and wet again 2 s after the last warning: a new episode, warned at once "
              "(v9.14: treated as a repeat, silent)", b.step(114.3, 0.2) == 1)
        b.s.wet = False
        b.step(120.0)
        n = 0
        for i in range(16):                                              # 3 s of a reading flickering every 0.2 s
            b.s.wet = (i % 2 == 0)
            n += b.step(121.0 + 0.2 * i, 0.12 if b.s.wet else 0.0)
        check("S5b control: a FLICKERING water reading cannot flood the voice (at most 2 warnings in 3 s)", n <= 2, n)
    finally:
        b.close()
    b = Bench()
    try:
        b.s.close = [("front", 100)]
        b.sp.muted = True
        n_off = b.step(200.0)
        b.sp.muted = False
        check("S2 a sensor reading 'very close' while the voice is off: requested on the first step after the voice "
              "comes on (v9.14: up to 5 s later)", n_off == 0 and b.step(200.1, 0.2) == 1, n_off)
        b.s.close = []
        b.step(200.6)
        b.s.close = [("front", 100)]
        n1 = b.step(201.2, 0.2)
        n2 = b.step(203.3, 0.2)
        check("S8 control: a near reading that drops out and returns is a new warning only after its 3 s floor",
              n1 == 0 and n2 == 1, (n1, n2))
        b.s.close = []
        check("S9 control: dry and nothing near stays silent", sum(b.step(300 + i) for i in range(5)) == 0)
    finally:
        b.close()
    b = Bench(fail=True)
    try:
        b.s.wet = True
        n = [b.step(500 + 0.5 * i, 0.15) for i in range(12)]            # 6 s, the player cannot start
        check("S6a a water warning whose player failed is requested again promptly (v9.14: not for 10 s)",
              n[0] == 1 and n[1] == 1, n)
        check("S6b control: the prompt retries are BOUNDED (first request + 3 retries, then the ordinary interval)",
              sum(n) == 4, n)
    finally:
        b.close()
    b = Bench(secs="1.5")
    try:
        b.s.wet = True
        n1 = b.step(600.0, 0.3)
        b.sp.toggle_mute()                                               # muted while the warning is playing
        time.sleep(0.3)
        n2 = sum(b.step(600.6 + 0.1 * i) for i in range(5))
        b.sp.toggle_mute()
        n3 = b.step(601.2, 0.2)
        check("S7 a water warning cut by MUTE is requested again on the first step after unmute (v9.14: after the "
              "rest of the 10 s)", (n1, n2, n3) == (1, 0, 1), (n1, n2, n3))
    finally:
        b.close()


# ================================================================== T: a steadily moving object keeps its identity
def layer(corridor=False):
    if corridor:
        cor = d.Corridor("0.30,0.70,0.42,0.58,0.45", W, H)
        return hl.HazardShadow(W, H, corridor=cor, min_overlap=0.25, min_height_frac=0.08)
    return hl.HazardShadow(W, H)


def run(h, maps):
    """One update per depth map (0.25 s apart); every spoken decision is reported completed. -> [(i, kind, ptrack)]."""
    out = []
    h.set_speech(True, True, 100.0)
    for i, props in enumerate(maps):
        t = 100 + 0.25 * i
        for dd in h.update(t, (0, 0), (0, 0), [], None, dict(seq=i, t_cap=t - .01, shift=(0, 0), props=props, info={}),
                           "ok"):
            out.append((i, dd["kind"], dd["ptrack"]))
            if dd.get("delivery") == "pending":
                h.ack(dd["ptrack"], "completed", dd["attempt"])
    return out


def piece(x, y=160, z=4.0, w=80, hh=160):
    return dict(box=[x, y, x + w, y + hh], z=z, in_path=True)


def one_identity(name, maps, corridor=False, want_new=1):
    h = layer(corridor)
    out = run(h, maps)
    news = [o for o in out if o[1] == "new"]
    check(name, h.ids["born"] == 1 and h.ids["died"] == 0 and len(news) == want_new,
          {"born": h.ids["born"], "died": h.ids["died"], "decisions": out})


def t_group():
    one_identity("T1 control: a stationary object is one identity, one first warning", [[piece(350)] for i in range(20)])
    one_identity("T2 control: a slowly moving object (5 px per map) is one identity", [[piece(350 + 5 * i)] for i in range(20)])
    one_identity("T3 an object moving steadily sideways (18 px per map, never missed) is ONE identity with ONE first "
                 "warning (v9.14: 4 identities, 3 warnings)", [[piece(350 + 18 * i)] for i in range(20)])
    one_identity("T4 the same moving steadily down the image (v9.14: 3 identities)",
                 [[piece(350, 160 + 18 * i)] for i in range(20)])
    h = layer()
    out = run(h, [[piece(350, z=4.0 * 0.92 ** i)] for i in range(30)])
    first = next((o for o in out if o[1] == "new"), None)
    check("T5 an object coming steadily nearer (8 % per map) is ONE identity (v9.14: 3)",
          h.ids["born"] == 1 and h.ids["died"] == 0, {"ids": dict(h.ids), "decisions": out})
    check("T12 ... and because it is the SAME identity, its approach is recognised: an URGENT decision for the "
          "identity that was first warned (v9.14: three ordinary first warnings, no urgent)",
          first is not None and any(o[1] == "urgent" and o[2] == first[2] for o in out), out)
    one_identity("T6 the reviewer's case: 12 maps, 18 px per map, entirely inside the REAL route outline "
                 "(v9.14: 3 identities, 2 warnings)",
                 [[dict(box=[510 + 18 * i, 500, 590 + 18 * i, 700], z=4.0, in_path=True)] for i in range(12)], corridor=True)
    one_identity("T11 control: an object that moves steadily and then stops stays one identity",
                 [[piece(350 + 18 * min(i, 8))] for i in range(20)])
    jit = [6, -6, 5, -5, 7, -4, 3, -7, 6, -6, 4, -5, 7, -3, 5, -6, 6, -5, 4, -4]
    one_identity("T9 control: a stationary object whose outline jitters by a few px is one identity",
                 [[piece(350 + jit[i], 160 + jit[-1 - i])] for i in range(20)])
    # ---- controls: DIFFERENT objects must stay different (the gates are not wider)
    h = layer()
    out = run(h, [[piece(350 + 18 * i, z=2.5), piece(800, z=4.0)] for i in range(16)])
    check("T7 control: an object moving steadily past a stationary one at another depth: two identities, each warned "
          "once, neither swallowed", h.ids["born"] == 2 and len({o[2] for o in out if o[1] == "new"}) == 2,
          {"ids": dict(h.ids), "decisions": out})
    h = layer()
    out = run(h, [[piece(350 + 18 * i)] + ([piece(350 + 18 * 10 + 120)] if i >= 10 else []) for i in range(13)])
    check("T8 control: a NEW object appearing 120 px ahead of a steadily moving one, at the same depth, is a new "
          "identity with its own first warning (not taken for the moving one)",
          h.ids["born"] == 2 and len({o[2] for o in out if o[1] == "new"}) == 2, {"ids": dict(h.ids), "decisions": out})
    h = layer()
    out = run(h, [[piece(350 + 18 * i)] if i < 8 else [piece(350 + 18 * 7 + 170)] for i in range(14)])
    check("T10 control: the moving object vanishes and something appears 170 px further on: NOT the same identity",
          h.ids["born"] == 2, {"ids": dict(h.ids), "decisions": out})


# ================================================================== Q: a valid warning does not expire behind others
T_GONE = [0.0]


def queue(n, secs="2.2", valid=None, urgent_at=None):
    """n obstacle warnings: the first, and when it has started the others at once. -> {name: [(t, status), ...]}"""
    T_GONE[0] = time.monotonic() + 3.0               # (Q2) C's obstruction stops being seen 3 s from now, while it waits
    sp = speaker(secs)
    names = [chr(65 + i) for i in range(n)]
    got = {k: [] for k in names + ["U"]}
    t0 = time.monotonic()
    cb = lambda k: (lambda s: got[k].append((round(time.monotonic() - t0, 2), s)))   # noqa: E731
    ok = valid or {}
    try:
        for i, k in enumerate(names):
            sp.say(f"Obstacle {k}. Please pause.", protect_s=1.3,
                   still_valid=d.finish_once_started(ok.get(k, lambda: True)), on_result=cb(k))
            if i == 0:
                wait_for(lambda: got["A"], 3)
        if urgent_at is not None:
            time.sleep(urgent_at)
            sp.say("Very close, front sensor.", priority=d.PRIO_URGENT, on_result=cb("U"))
        wait_for(lambda: all(g and g[-1][1] != "started" for k, g in got.items() if k != "U" or urgent_at is not None),
                 3.5 * n + 6)
    finally:
        sp.close()
    return got


def q_group():
    g = queue(3)
    check("Q1 three valid obstacle warnings one after another: ALL three are completed (v9.14: the third is dropped "
          "as stale although it waited only for the first two)", all(g[k] and g[k][-1][1] == "completed" for k in "ABC"), g)
    g = queue(3, valid={"C": lambda: time.monotonic() < T_GONE[0]})
    check("Q2 control: a queued warning whose obstruction is no longer seen when its turn comes is DROPPED, not played",
          g["C"] and g["C"][-1][1] == "dropped:invalid" and not any(s == "started" for _, s in g["C"]), g["C"])
    g = queue(4)
    last = {k: g[k][-1][1] if g[k] else None for k in "ABCD"}
    check("Q3a a full queue (one playing + three waiting, the queue's capacity): all four are completed; the fourth "
          "waited about 6.7 s behind the others", all(v == "completed" for v in last.values()), last)
    g = queue(4, secs="3.3")
    last = {k: g[k][-1][1] if g[k] else None for k in "ABCD"}
    check("Q3b control: the allowance is BOUNDED (8 s) - with 3.3 s clips the fourth would start about 10 s late: it is "
          "dropped as stale and REPORTED, not played late", last["C"] == "completed" and last["D"] == "dropped:stale", last)
    g = queue(6)
    last = {k: g[k][-1][1] if g[k] else None for k in "ABCDEF"}
    check("Q3c control (unchanged rule): more than three waiting -> the oldest waiting ones are dropped as overflow "
          "and REPORTED (the hazard layer then decides again), never silently",
          [k for k in "ABCDEF" if last[k] == "dropped:overflow"] == ["B", "C"] and last["F"] == "completed", last)
    g = queue(2, urgent_at=0.3)
    st = {k: next((t for t, s in g[k] if s == "started"), None) for k in "ABU"}
    check("Q4 an URGENT warning goes before a queued ordinary warning, and that ordinary warning is then still spoken "
          "(start order A, urgent, B). v9.14: B expired while the urgent one played, because only obstacle warnings "
          "counted as occupying the voice", None not in st.values() and st["A"] < st["U"] < st["B"], g)


attempt("S group could not run", s_group)
attempt("T group could not run", t_group)
attempt("Q group could not run", q_group)
B.finish(fails)
