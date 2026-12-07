#!/usr/bin/env python3
"""Regression cases for the independent follow-up review of v9.2 (2026-11-15). No camera, GPU, microphone or sound:
the 'players' are sleep / sh stand-ins, exactly as in the review's reproductions.
Run against any build:  SAFESTEP_BUILD=<build folder> python3 test_delivery_v93.py     (v9.2 FAILS the non-controls)
R1 a player LAUNCH error reports failure, leaves the speech worker alive, and the next warning still plays
R2 a player that FAILS is not an interruption and is never 'delivered'; invalid cached audio -> permitted fallback
R3 when an existing (baseline) warning fails or is undone, the hazard layer's inherited coverage is revoked
R4 the runner returns non-zero when any test fails; every test log carries loaded-module provenance
'Delivered' below means PLAYBACK COMPLETED (or its protected part did). It never means 'heard'."""
import os
import subprocess
import sys
import tempfile
import time
import wave

import _buildroot as B

B.use()
import hazard_layer as hl  # noqa: E402

d = B.load("demo", "detect_demo.py")
fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{str(info)[:330]}]"), flush=True)
    fails += 0 if cond else 1


def attempt(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        check(name, False, f"{type(e).__name__}: {e}")


def speaker(cmd, max_age=1.5):
    return d.Speaker("v", 0, 0, max_age, cmd_for=cmd)


def wait_for(pred, timeout):
    t0 = time.monotonic()
    while not pred() and time.monotonic() - t0 < timeout:
        time.sleep(0.01)
    return pred()


def final(got):
    return [g for g in got if g != "started"]


W1 = "Obstacle ahead. Please pause."
STILL = (0.0, 0.0)
ONE = [580, 350, 700, 470]


def run_layer(seconds, hook=None, baseline_fn=None, props_fn=None, setup=None):
    """Hazard layer on synthetic input. hook(h, t, out) acts between frames. -> (decisions, layer)"""
    h = hl.HazardShadow(1280, 720)
    h.set_speech(True, True, 100.0)
    if setup:
        setup(h)
    out, latest = [], None
    for i in range(int(seconds * 15)):
        now = 100.0 + i / 15.0
        t = now - 100.0
        if i % 3 == 0:
            props = props_fn(t) if props_fn else [(ONE, 4.0)]
            latest = {"seq": i, "t_cap": now - 0.05, "shift": STILL,
                      "props": [{"box": list(b), "z": z, "in_path": True} for b, z in props], "info": {}}
        if hook:
            hook(h, t, out)
        base, alert = baseline_fn(t) if baseline_fn else ([], None)
        for dd in h.update(now, STILL, STILL, base, alert, latest, "ok", frame=None):
            out.append((round(t, 2), dd["kind"], dd["ptrack"]))
    return out, h


def layer_with_status(status_fn, seconds=8.0):
    """One decision, then the given final speech status for it. -> decisions"""
    def hook(h, t, out):
        if len(out) == 1 and not getattr(h, "_t_acked", False):
            h._t_acked = True
            for s in status_fn():
                h.ack(out[0][2], s)
    return run_layer(seconds, hook=hook)[0]


# ================================================================== R1 launch failure
def r1():
    got = []
    sp = speaker(lambda text: ["/nonexistent/safestep-test-player", text])
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=1.3, on_result=lambda s: got.append(s))
    wait_for(lambda: bool(final(got)), 3.0)
    alive = sp.thread.is_alive()
    check("R1a a player that cannot be launched -> the item reports a FAILURE (not silence, not 'completed')",
          len(final(got)) == 1 and final(got)[0].startswith("failed"), got)
    check("R1b ... and the speech worker is still alive", alive, f"worker alive: {alive}")
    got2 = []
    sp.cmd_for = lambda text: ["sleep", "0.3"]
    sp.say("Obstacle on your left. Please pause.", priority=d.PRIO_WARNING, protect_s=1.3, on_result=lambda s: got2.append(s))
    wait_for(lambda: "completed" in got2, 3.0)
    sp.close()
    check("R1c the NEXT warning after a launch failure still plays to the end", got2 == ["started", "completed"], got2)
    st = final(got)[0] if final(got) else "failed:launch"
    o = layer_with_status(lambda: [st])
    check("R1d hazard layer: a warning whose player could not start is NOT 'warned' -> decided again",
          len(o) >= 2 and o[0][2] == o[1][2], o)


attempt("R1 launch failure", r1)


def r1_stuck():
    o, h = run_layer(24.0)                               # the speech side never reports anything at all
    check("R1e a pending warning with NO report for 15 s is treated as failed (bounded), and decided again",
          len(o) >= 2 and o[1][0] >= 15.0, o)
    o, h = run_layer(24.0, hook=lambda h, t, out: (len(out) == 1 and not getattr(h, "_a", 0)
                                                   and (setattr(h, "_a", 1), h.ack(out[0][2], "started"),
                                                        h.ack(out[0][2], "completed"))) and None)
    check("R1f control: a warning reported 'completed' is not repeated by the pending time limit", len(o) == 1, o)


attempt("R1e/f bounded pending", r1_stuck)


def r1_stuck_player():
    got = []
    sp = speaker(lambda text: ["sleep", "60"])            # a player that does not exit
    sp.max_warn_play_s = 1.0                              # (the real limit is 12 s; shortened for the test)
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=1.3, on_result=lambda s: got.append(s))
    wait_for(lambda: bool(final(got)), 4.0)
    st = final(got)[0] if final(got) else "none"
    check("R1g a player that never exits is killed after the limit and reported failed (not cut, not completed)",
          st.startswith("failed:stuck"), got)
    got2 = []
    sp.cmd_for = lambda text: ["sleep", "0.3"]
    sp.say("Obstacle on your left. Please pause.", priority=d.PRIO_WARNING, protect_s=1.3, on_result=lambda s: got2.append(s))
    wait_for(lambda: "completed" in got2, 3.0)
    sp.close()
    check("R1h ... and the next warning then plays to the end", got2 == ["started", "completed"], got2)
    o = layer_with_status(lambda: ["started", st if st != "none" else "failed:stuck:1.00"])
    check("R1i hazard layer: a stuck playback is NOT delivered -> decided again", len(o) >= 2, (st, o))


attempt("R1g-i stuck player", r1_stuck_player)


# ================================================================== R2 failure vs intentional interruption
def r2():
    got = []
    sp = speaker(lambda text: ["sh", "-c", "sleep 1.2; exit 1"])
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=1.3, on_result=lambda s: got.append(s))
    wait_for(lambda: bool(final(got)), 4.0)
    sp.close()
    st_fail = final(got)[0] if final(got) else "none"
    check("R2a a player that exits with an ERROR after 1.2 s is reported as failed, not as a cut", st_fail.startswith("failed"), got)
    o = layer_with_status(lambda: ["started", st_fail])
    check("R2b hazard layer: that failed playback is NOT delivered (warned state restored, decided again)", len(o) >= 2, (st_fail, o))
    got = []
    sp = speaker(lambda text: ["sh", "-c", "sleep 0.15; exit 1"])
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=1.3, on_result=lambda s: got.append(s))
    wait_for(lambda: bool(final(got)), 3.0)
    sp.close()
    check("R2c a player failing after 0.15 s is also reported as failed", bool(final(got)) and final(got)[0].startswith("failed"), got)

    got = []
    sp = speaker(lambda text: ["sleep", "3.0"])
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=1.3, on_result=lambda s: got.append(s))
    time.sleep(1.1)
    sp.say("Camera disconnected", priority=d.PRIO_URGENT)      # an intentional interruption after 1.1 s
    wait_for(lambda: bool(final(got)), 3.0)
    time.sleep(0.2)
    sp.close()
    st_cut = final(got)[0] if final(got) else "none"
    check("R2d control: an INTENTIONAL interruption is reported as a cut, not as a failure", st_cut.startswith("cut:"), got)
    o = layer_with_status(lambda: ["started", st_cut])
    check("R2e a warning interrupted after 1.1 s, before its protected 1.3 s, is NOT delivered -> decided again",
          len(o) >= 2, (st_cut, o))

    got = []
    sp = speaker(lambda text: ["sleep", "3.0"], max_age=5.0)
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=1.3, on_result=lambda s: got.append(s))
    time.sleep(0.3)
    sp.say("Obstacle on your right. Please pause.", priority=d.PRIO_WARNING, protect_s=1.3)   # waits for the protection
    wait_for(lambda: bool(final(got)), 4.0)
    time.sleep(0.2)
    sp.close()
    st_rep = final(got)[0] if final(got) else "none"
    o = layer_with_status(lambda: ["started", st_rep])
    # v9.7: the expectation was "replaced after its protected part -> cut, counts as played". Policy changed by the
    # owner: the next equal-priority warning waits, so the first completes. Still one decision (no ping-pong).
    check("R2f (policy changed in v9.7) control: a warning is NOT replaced by the next equal-priority warning: it "
          "completes and counts as played (no ping-pong)", st_rep == "completed" and len(o) == 1, (st_rep, o))

    got = []
    sp = speaker(lambda text: ["sleep", "0.3"])
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=1.3, on_result=lambda s: got.append(s))
    wait_for(lambda: "completed" in got, 3.0)
    sp.close()
    o = layer_with_status(lambda: ["started", "completed"])
    check("R2g control: successful playback -> 'completed', delivered, no repeat", got == ["started", "completed"] and len(o) == 1, (got, o))


attempt("R2 failure vs interruption", r2)


def r2_audio():
    tmp = tempfile.mkdtemp()
    bad = os.path.join(tmp, "bad.wav")
    open(bad, "wb").write(b"this is not audio" * 20)
    good = os.path.join(tmp, "good.wav")
    w = wave.open(good, "wb")
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(22050)
    w.writeframes(b"\x00\x00" * 4000)
    w.close()
    played = []
    sp = speaker(lambda text: (played.append(text), ["sleep", "0.2"])[1])
    sp.wav_for = lambda text: bad
    sp.wav_peek = sp.wav_for
    got = []
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=1.3, on_result=lambda s: got.append(s))
    wait_for(lambda: bool(final(got)), 3.0)
    sp.close()
    check("R2h a cached file that is NOT valid audio is not used: the warning goes to the old voice, logged",
          ("old_voice", W1) in sp.log and got == ["started", "completed"], (sp.log, got))
    sp = speaker(lambda text: ["sleep", "0.2"])
    sp.wav_for = lambda text: good
    sp.wav_peek = sp.wav_for
    got = []
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=1.3, on_result=lambda s: got.append(s))
    wait_for(lambda: bool(final(got)), 3.0)
    sp.close()
    check("R2i control: a valid cached file is used (no fallback)", not any(e == "old_voice" for e, _ in sp.log)
          and got == ["started", "completed"], (sp.log, got))
    # the FILE player itself fails at run time (file passed validation): fall back to the old voice, once
    calls = []
    sp = speaker(lambda text: (calls.append("old:" + text), ["sleep", "0.2"])[1])
    sp.wav_for = lambda text: good
    sp.wav_peek = sp.wav_for
    sp.use_files, sp.file_cmd = True, (lambda path: (calls.append("file:" + path), ["sh", "-c", "exit 1"])[1])
    got = []
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=1.3, on_result=lambda s: got.append(s))
    wait_for(lambda: bool(final(got)), 4.0)
    sp.close()
    check("R2j the file player FAILS while playing a warning -> it is spoken again in the old voice, and that is reported",
          any(c.startswith("file:") for c in calls) and ("old:" + W1) in calls and ("old_voice", W1) in sp.log
          and final(got) == ["completed"], (calls, sp.log, got))
    calls = []
    sp = speaker(lambda text: (calls.append("old:" + text), ["sleep", "0.2"])[1])
    sp.wav_for = lambda text: good
    sp.wav_peek = sp.wav_for
    sp.use_files, sp.file_cmd = True, (lambda path: (calls.append("file:" + path), ["sh", "-c", "exit 1"])[1])
    got = []
    sp.say("A status sentence.", priority=d.PRIO_STATUS, on_result=lambda s: got.append(s))
    wait_for(lambda: bool(final(got)), 4.0)
    sp.close()
    check("R2k the file player fails on a STATUS message -> reported failed, NOT spoken in the old voice",
          not any(c.startswith("old:") and c != "old:x" for c in calls)      # "old:x" = the Speaker probing which player is set
          and bool(final(got)) and final(got)[0].startswith("failed"), (calls, got))


attempt("R2h-k invalid / failing cached audio", r2_audio)


# ================================================================== R3 coverage across the two layers
BOX = [560, 340, 720, 480]


def base(t, alert_at=1.0, undone_at=None):
    alerted = t >= alert_at and (undone_at is None or t < undone_at)
    b = [{"id": 7, "label": "obstacle (no label)", "box": list(BOX), "inside": True, "alerted": alerted, "decision": ""}]
    a = {"id": 7, "label": "obstacle (no label)", "box": list(BOX)} if alert_at <= t < alert_at + 0.06 else None
    return b, a


def r3():
    props = lambda t: [(BOX, 4.0)]                        # noqa: E731
    o, h = run_layer(8.0, baseline_fn=lambda t: base(t), props_fn=props)
    check("R3a control: the existing warning stays alerted -> the hazard layer adds no duplicate", len(o) == 0, o)
    o, h = run_layer(8.0, baseline_fn=lambda t: base(t, undone_at=1.5), props_fn=props)
    check("R3b the existing warning is undone (its track no longer alerted) -> the inherited coverage is revoked and "
          "the hazard layer gives its own first warning", len(o) == 1 and o[0][0] >= 1.5, o)

    def tell(status):
        def hook(h, t, out):
            if t >= 1.5 and not getattr(h, "_told", False):
                h._told = True
                h.baseline_delivery(7, status, 100.0 + t)
        return hook
    # the track is still shown as alerted (as if the undo had not reached the list): only the explicit report tells
    o, h = run_layer(8.0, baseline_fn=lambda t: base(t), props_fn=props, hook=tell("undone"))
    check("R3c the main loop reports the existing warning as NOT delivered -> coverage for that attempt revoked",
          len(o) == 1 and o[0][0] >= 1.5, o)
    o, h = run_layer(8.0, baseline_fn=lambda t: base(t), props_fn=props, hook=tell("delivered"))
    check("R3d control: reported as delivered -> coverage kept, no duplicate", len(o) == 0, o)

    # both layers, voice off then on: nothing while muted; after unmute exactly ONE warning for the one object
    def muted_then_on(h, t, out):
        h.set_speech(True, t >= 4.0, 100.0 + t)
        if 1.5 <= t and not getattr(h, "_u", False):
            h._u = True
            h.baseline_delivery(7, "unspoken", 100.0 + t)
        if t >= 4.0 and not getattr(h, "_r", False):
            h._r = True
            h.baseline_delivery(7, "undone", 100.0 + t)          # the filter re-evaluates at unmute
    o, h = run_layer(9.0, baseline_fn=lambda t: base(t, undone_at=4.0), props_fn=props, hook=muted_then_on)
    after = [x for x in o if x[0] >= 4.0]
    check("R3e voice off: existing warning unspoken, object still there at unmute, existing filter stays silent -> the "
          "hazard layer warns once after unmute, nothing before", len(after) == 1 and len(o) == 1, o)

    def realert(t):
        b, a = base(t, undone_at=4.0)
        if t >= 4.4:
            b[0]["alerted"] = True
        if 4.4 <= t < 4.46:
            a = {"id": 7, "label": "obstacle (no label)", "box": list(BOX)}
        return b, a
    o, h = run_layer(9.0, baseline_fn=realert, props_fn=props, hook=muted_then_on)
    check("R3f same, but the existing filter re-alerts 0.4 s after unmute -> the hazard layer adds nothing (one warning "
          "across both layers)", len(o) == 0, o)


attempt("R3 coverage across layers", r3)


# ================================================================== R4 runner status and provenance
def r4():
    runner = [f for f in sorted(os.listdir(os.path.join(B.ROOT, "tests"))) if f.startswith("run_tests") and f.endswith(".sh")]
    rp = os.path.join(B.ROOT, "tests", runner[0])
    rcs = {}
    for name, body in (("failing", "import sys\nprint('FAIL forced')\nsys.exit(1)\n"),
                       ("passing", "import _buildroot\nprint('PASS ok')\n_buildroot.finish(0)\n")):
        tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(tmp, "b", "tests"))
        open(os.path.join(tmp, "b", "tests", "test_x.py"), "w").write(body)
        open(os.path.join(tmp, "b", "tests", "_buildroot.py"), "w").write(open(os.path.join(B.TESTS, "_buildroot.py")).read())
        r = subprocess.run(["bash", rp, os.path.join(tmp, "b"), os.path.join(tmp, "out")], stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True, timeout=120, env=dict(os.environ, SAFESTEP_BUILD=""))
        rcs[name] = r.returncode
    check("R4a the test runner exits non-zero when a test fails, and zero when all pass",
          rcs.get("failing", 0) != 0 and rcs.get("passing", 1) == 0, rcs)
    tests_dir = os.path.join(B.ROOT, "tests")
    HIST = {"test_v76.py", "test_ports.py", "test_regress_v80.py"}
    noimp = [fn for fn in sorted(os.listdir(tests_dir)) if fn.startswith("test_") and fn.endswith(".py") and fn not in HIST
             and "import _buildroot" not in open(os.path.join(tests_dir, fn)).read()]
    check("R4b every test file loads the provenance module", not noimp, noimp)
    miss = []
    for fn in ("test_naming.py", "test_health.py", "test_repeats.py", "test_sensors.py"):
        r = subprocess.run([sys.executable, os.path.join(tests_dir, fn)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, timeout=300, env=dict(os.environ, SAFESTEP_BUILD=B.ROOT))
        if "PROVENANCE" not in r.stdout or "BUILD ROOT" not in r.stdout:
            miss.append(fn)
    check("R4c four of the tests whose logs had no provenance now print it", not miss, miss)


attempt("R4 runner status and provenance", r4)

B.finish(fails)
