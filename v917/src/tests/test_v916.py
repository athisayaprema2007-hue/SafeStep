#!/usr/bin/env python3
"""Cases for the two changes of v9.16 (the two defects still open after the v9.15 review), each with controls for what
must NOT change. No camera, GPU inference, microphone or sound: synthetic proposals / sensor states and timestamps, the
real Speaker with silent stand-in players, the real hazard layer, and the sensor-speech block taken unchanged out of the
real main().
Run against any build:  SAFESTEP_BUILD=<build folder> python3 test_v916.py

I  identity: a NEW object must not take a warned identity and its warning.
   I1, I2 fail on v9.15 (one identity; the new object never gets a first warning).
D  duplicates: at most one copy of a sensor phrase waiting or playing at a time.
   D1, D3 fail on v9.15 (copies of the same urgent phrase pile up while the voice is slow).
Controls (I3-I6, D2, D4, D5) pass on both builds."""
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


# ================================================================== I: identity collisions
def layer():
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


def i_group():
    # A warned object moves sideways (20 px per map) and comes nearer (8 % per map), then is no longer seen. A different
    # object appears where A was heading, at the depth A had LEFT (A's median depth, 29 % behind where A now is).
    # Neither of A's positions fits it: not where A was (60 px from A's median foot), not where A is expected (depth).
    approach = [[piece(350 + 20 * i, z=4.0 * 0.92 ** i)] for i in range(10)]
    other = [[piece(350 + 20 * 10, z=4.0 * 0.92 ** 7)] for _ in range(8)]
    h = layer()
    out = run(h, approach + other)
    first_a = next((o for o in out if o[1] == "new"), None)
    later = [o for o in out if o[0] >= 10 and o[1] == "new"]
    check("I1 a different object appearing where a warned moving one was heading, at the depth it had left, is a NEW "
          "identity (v9.15: it took the warned identity: foot of one hypothesis, depth of the other)",
          h.ids["born"] == 2, {"ids": dict(h.ids), "decisions": out})
    check("I2 ... and it gets its own first warning (v9.15: never warned)",
          first_a is not None and len(later) == 1 and later[0][2] != first_a[2], out)
    # controls: v9.15's moving-object tracking must stay as it was
    h = layer()
    out = run(h, [[piece(350 + 18 * i)] for i in range(20)])
    check("I3 control: an object moving steadily sideways is still ONE identity with ONE first warning",
          h.ids["born"] == 1 and len([o for o in out if o[1] == "new"]) == 1, {"ids": dict(h.ids), "decisions": out})
    h = layer()
    out = run(h, [[piece(350 + 18 * i, z=4.0 * 0.92 ** i)] for i in range(20)])
    check("I4 control: an object moving sideways AND coming nearer is still ONE identity",
          h.ids["born"] == 1 and h.ids["died"] == 0, {"ids": dict(h.ids), "decisions": out})
    h = layer()
    out = run(h, [[piece(350, z=4.0 * 0.92 ** i)] for i in range(30)])
    first = next((o for o in out if o[1] == "new"), None)
    check("I5 control: an object coming steadily nearer is one identity and gets its URGENT decision",
          h.ids["born"] == 1 and first is not None and any(o[1] == "urgent" and o[2] == first[2] for o in out), out)
    # a real PART of a track (a smaller piece inside it, similar depth) while the track's own piece is missing
    h = layer()
    maps = [[piece(350, w=160, hh=200)] for _ in range(8)] + [[piece(390, y=220, w=70, hh=140, z=4.2)] for _ in range(4)]
    out = run(h, maps)
    check("I6 control: a smaller piece inside a track at its depth is still taken as PART of it (no new identity)",
          h.ids["born"] == 1 and len([o for o in out if o[1] == "new"]) == 1, {"ids": dict(h.ids), "decisions": out})


# ================================================================== D: no duplicate sensor phrases
def speaker(secs):
    return d.Speaker("v", 0, 0, 1.5, cmd_for=lambda text: [sys.executable, "-c", GRACEFUL % secs])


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
    """The real sensor block of main(); the real Speaker with a silent player. The sensor clock runs `speed` times
    faster than the wall clock so that a 5 s / 10 s interval passes while one slow phrase is still playing."""

    def __init__(self, secs):
        self.s = Sensors()
        self.sp = speaker(secs)
        self.ns = dict(d.__dict__)
        self.ns.update(args=types.SimpleNamespace(sensor_voice=True), sensors=self.s, speaker=self.sp,
                       sensor_near_said={})

    def step(self, t):
        n0 = self.sp.seq
        self.ns["mono"] = t
        exec(_code, self.ns)
        return self.sp.seq - n0

    def copies(self, text):
        """copies of `text` waiting in the queue or playing now"""
        with self.sp.cv:
            n = sum(1 for it in self.sp.items if it[3] == text)
        cur = self.sp.current_item
        return n + (1 if cur is not None and cur[3] == text else 0)

    def close(self):
        self.sp.close()


def drive(b, text, t0, n, dt_sensor, dt_wall):
    reqs, worst = 0, 0
    for i in range(n):
        reqs += b.step(t0 + dt_sensor * i)
        time.sleep(dt_wall)
        worst = max(worst, b.copies(text))
    return reqs, worst


def d_group():
    # D1: a near reading that stays; the voice is slow (each phrase takes 1.2 s of wall time) and the sensor clock runs
    # fast (0.5 s per step, 0.05 s wall): the 5 s interval passes several times while one copy is still playing.
    b = Bench("1.2")
    try:
        b.s.close = [("front", 100)]
        text = "Very close, front sensor."
        reqs, worst = drive(b, text, 1000.0, 60, 0.5, 0.05)
        check("D1 a 'very close' reading that stays while the voice is slow: never more than ONE copy of the phrase "
              "waiting or playing (v9.15: copies pile up and are spoken back to back)", worst <= 1, (reqs, worst))
        check("D2 control: it is still repeated after it was delivered (more than one request in 30 s of sensor time)",
              reqs >= 2, reqs)
    finally:
        b.close()
    # D3: the same for water, behind a long urgent phrase that occupies the voice
    b = Bench("1.0")
    try:
        b.s.wet = True
        text = "Water detected. Please pause."
        reqs, worst = drive(b, text, 2000.0, 60, 0.6, 0.05)
        check("D3 a wet water probe while the voice is slow: never more than ONE copy waiting or playing (v9.15: "
              "piled up)", worst <= 1, (reqs, worst))
    finally:
        b.close()
    # D4: a request whose report never arrives does not block the key for ever (released after pending_max)
    s = Sensors()
    s.close = [("left", 90)]
    said = {}
    first = d.sensor_speech(s, 10.0, said)
    blocked = [d.sensor_speech(s, 10.0 + t, said) for t in (6.0, 11.0)]
    released = d.sensor_speech(s, 26.0, said)
    check("D4 control: a request with no report at all is released after pending_max (15 s), then requested again",
          len(first) == 1 and released and released[0][0] is not None
          and ("out:left" not in said or said["out:left"][1] == 26.0), (first, blocked, released, said))
    # D5: a delivered request releases the key at once; the ordinary 5 s interval then applies
    said = {}
    d.sensor_speech(s, 10.0, said)
    said.setdefault("res:left", []).extend([[said["att:left"], "started"], [said["att:left"], "completed"]])
    a = d.sensor_speech(s, 13.0, said)
    b2 = d.sensor_speech(s, 15.2, said)
    check("D5 control: after a COMPLETED report the phrase is not repeated within 5 s, and is repeated after it",
          a == [] and len(b2) == 1, (a, b2))


attempt("I group could not run", i_group)
attempt("D group could not run", d_group)
B.finish(fails)
