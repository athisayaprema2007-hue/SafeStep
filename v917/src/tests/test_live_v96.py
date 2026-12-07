#!/usr/bin/env python3
"""Regression cases for the two findings of the live listening check of v9.5 (2026-11-15). No camera, no GPU model, no
microphone. Stand-in players are silent Python processes. ONE case (S6) uses the real file player (paplay) on a file
of digital silence, because the defect is in how that real player exits; it is skipped where paplay or a sound server
is not available. Nothing audible is played.
Run against any build:  SAFESTEP_BUILD=<build folder> python3 test_live_v96.py     (v9.5 FAILS the non-controls)
S  a playback ended BY the Speaker is reported "cut:<played>:<needed>", also when the player exits 0 on being stopped
K  a hazard-layer warning that has started plays to its end when its obstruction is briefly not seen"""
import os
import shutil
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
BOX = [580, 350, 700, 470]
# like the real file player: exits 0 when it is stopped (SIGTERM), and 0 when it ends by itself
GRACEFUL = "import signal,sys,time;signal.signal(signal.SIGTERM,lambda *a:sys.exit(0));time.sleep(%s)"
PLAIN = "import time;time.sleep(%s)"                       # the stand-in used so far: killed by SIGTERM (exit -15)


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{str(info)[:420]}]"), flush=True)
    fails += 0 if cond else 1


def attempt(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        check(name, False, f"{type(e).__name__}: {e}")


def final(got):
    return [g for g in got if g != "started"]


def wait_for(pred, timeout):
    t0 = time.monotonic()
    while not pred() and time.monotonic() - t0 < timeout:
        time.sleep(0.01)
    return pred()


def speaker(code=GRACEFUL, secs="3"):
    return d.Speaker("v", 0, 0, 5.0, cmd_for=lambda text: [sys.executable, "-c", code % secs])


def played_needed(status):
    p = status.split(":")
    return (float(p[1]), float(p[2])) if p[0] == "cut" and len(p) >= 3 else (None, None)


def delivered(status):
    """The delivery rule of both layers (v9.3 R2)."""
    p, n = played_needed(status)
    return status == "completed" or (p is not None and n > 0 and p >= n)


# ================================================================== S: cut or completed
def s_cases():
    for name, code in (("S1 a player that exits 0 when stopped (as the real one does)", GRACEFUL),
                       ("S2 control: a player that is killed when stopped (the stand-in used so far)", PLAIN)):
        sp, got = speaker(code), []
        sp.say("Obstacle ahead. Please pause.", priority=d.PRIO_WARNING, protect_s=1.3, on_result=got.append)
        wait_for(lambda: "started" in got, 2.0)
        time.sleep(0.4)
        sp.toggle_mute()                                     # the voice is switched off 0.4 s into the warning
        wait_for(lambda: bool(final(got)), 3.0)
        st = final(got)[0] if final(got) else "none"
        sp.close()
        check(name + ": a warning stopped by MUTE after 0.4 s of its protected 1.3 s is reported cut, and is not "
              "delivered", st.startswith("cut:") and not delivered(st), got)

    sp, g1, g2 = speaker(), [], []
    sp.say("Obstacle ahead. Please pause.", priority=d.PRIO_WARNING, protect_s=1.3, on_result=g1.append)
    wait_for(lambda: "started" in g1, 2.0)
    time.sleep(0.3)
    sp.say("Urgent.", priority=d.PRIO_URGENT, protect_s=1.3, on_result=g2.append)
    wait_for(lambda: bool(final(g1)) and "started" in g2, 3.0)
    st = final(g1)[0] if final(g1) else "none"
    sp.close()
    check("S3 a warning interrupted by an URGENT one after 0.3 s is reported cut and not delivered; the urgent one starts",
          st.startswith("cut:") and not delivered(st) and "started" in g2, (g1, g2))

    sp, g1, g2 = speaker(), [], []
    sp.say("Obstacle on your left. Please pause.", priority=d.PRIO_WARNING, protect_s=0.5, on_result=g1.append)
    wait_for(lambda: "started" in g1, 2.0)
    time.sleep(0.2)
    sp.say("Obstacle ahead. Please pause.", priority=d.PRIO_WARNING, protect_s=0.5, on_result=g2.append)
    wait_for(lambda: bool(final(g1)), 5.0)
    st = final(g1)[0] if final(g1) else "none"
    sp.close()
    # v9.7: the expectation was "replaced after its protected part -> cut with played >= needed". The owner changed
    # the policy: a playing obstacle warning is finished first. Same scenario, new expected outcome.
    check("S4 (policy changed in v9.7) a waiting equal-priority warning does NOT replace the playing one: the first "
          "ends by itself and is reported completed", st == "completed", g1)

    sp, got = speaker(secs="0.4"), []
    sp.say("Obstacle ahead. Please pause.", priority=d.PRIO_WARNING, protect_s=1.3, on_result=got.append)
    wait_for(lambda: bool(final(got)), 3.0)
    sp.close()
    check("S5 control: a clip that ends by itself is reported completed", got == ["started", "completed"], got)


def s_real_player():
    if not shutil.which("paplay") or subprocess.run(["pactl", "info"], stdout=subprocess.DEVNULL,
                                                    stderr=subprocess.DEVNULL).returncode != 0:
        print("SKIP S6 real file player: paplay or a sound server is not available here", flush=True)
        return
    wav = os.path.join(tempfile.mkdtemp(), "silence.wav")
    with wave.open(wav, "wb") as w:                          # 3 s of digital silence: nothing audible
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(b"\x00\x00" * 22050 * 3)
    p = subprocess.Popen(["paplay", wav])
    time.sleep(0.5)
    p.terminate()
    rc = p.wait(timeout=3)
    print(f"INFO S6 paplay stopped after 0.5 s of a 3 s silent file exits with code {rc}", flush=True)
    sp, got = d.Speaker("v", 0, 0, 5.0, cmd_for=lambda text: ["paplay", wav]), []
    sp.say("Obstacle ahead. Please pause.", priority=d.PRIO_WARNING, protect_s=1.3, on_result=got.append)
    wait_for(lambda: "started" in got, 2.0)
    time.sleep(0.4)
    sp.toggle_mute()
    wait_for(lambda: bool(final(got)), 3.0)
    st = final(got)[0] if final(got) else "none"
    sp.close()
    check("S6 REAL file player on a silent file: stopped by mute after 0.4 s -> reported cut, not delivered",
          st.startswith("cut:") and not delivered(st), (got, f"paplay exit code when stopped: {rc}"))


def s_layer():
    """Speaker + hazard layer as in the main loop: a hazard warning stopped by mute 0.4 s in must not count as delivered."""
    sp = speaker()
    h = hl.HazardShadow(1280, 720)
    start = time.monotonic()
    ev, acks, seq, muted_at, unmuted_at = [], [], 0, None, None
    try:
        while time.monotonic() - start < 7:
            now = time.monotonic()
            h.set_speech(True, sp.enabled and not sp.muted, now)
            latest = dict(seq=seq, t_cap=now - .01, shift=(0, 0), props=[dict(box=BOX, z=4., in_path=True)], info={})
            seq += 1
            for dd in h.update(now, (0, 0), (0, 0), [], None, latest, "ok"):
                ev.append((round(now - start, 2), dd["kind"], dd.get("attempt"), dd.get("delivery")))
                sp.say("Obstacle ahead. Please pause.", priority=d.PRIO_WARNING, protect_s=1.3,
                       on_result=lambda st, pid=dd["ptrack"], aid=dd.get("attempt"): (
                           acks.append((round(time.monotonic() - start, 2), aid, st)),
                           h.ack(pid, st, aid) if aid is not None else h.ack(pid, st)))
            if muted_at is None and any(a[2] == "started" for a in acks):
                t_s = next(a[0] for a in acks if a[2] == "started")
                if now - start - t_s >= 0.4:
                    sp.toggle_mute()
                    muted_at = now
            if muted_at is not None and unmuted_at is None and now - muted_at > 1.5:
                sp.toggle_mute()
                unmuted_at = now
            time.sleep(.05)
    finally:
        sp.close()
    first = next((a for a in acks if a[2] != "started"), None)
    spoken = [e for e in ev if e[3] == "pending"]
    check("S7 Speaker + hazard layer: a hazard warning stopped by mute 0.4 s in is NOT delivered; after the voice "
          "returns the hazard is warned again",
          first is not None and first[2].startswith("cut:") and h.n.get("undelivered", 0) >= 1 and len(spoken) >= 2,
          (ev, acks, h.n))


# ================================================================== K: a started hazard warning is finished
def k_cases():
    def gone_during(mark, secs="1.6"):
        sp, got, valid = speaker(secs=secs), [], [True]
        fn = (lambda: valid[0])
        if mark:
            getattr(d, "finish_once_started", lambda f: f)(fn)
        sp.say("Obstacle on your left. Please pause.", priority=d.PRIO_WARNING, protect_s=0.3, still_valid=fn,
               on_result=got.append)
        wait_for(lambda: "started" in got, 2.0)
        t0 = time.monotonic()
        time.sleep(0.3)
        valid[0] = False                                     # the obstruction is not seen any more
        wait_for(lambda: bool(final(got)), 4.0)
        el = time.monotonic() - t0
        sp.close()
        return got, el
    got, el = gone_during(True)
    check("K1 a hazard warning that has started plays to its end although its obstruction is no longer seen",
          got == ["started", "completed"] and el >= 1.4, (got, round(el, 2)))
    got, el = gone_during(False)
    check("K2 control: a caller that did not opt in is still cut when its obstruction has gone (unchanged)",
          bool(final(got)) and final(got)[0].startswith("cut:"), (got, round(el, 2)))

    sp, g0, g1 = speaker(secs="0.8"), [], []
    fn = getattr(d, "finish_once_started", lambda f: f)(lambda: False)
    sp.say("Obstacle ahead. Please pause.", priority=d.PRIO_WARNING, protect_s=1.3, on_result=g0.append)
    time.sleep(0.1)
    sp.say("Obstacle on your left. Please pause.", priority=d.PRIO_WARNING, protect_s=1.3, still_valid=fn,
           on_result=g1.append)
    wait_for(lambda: bool(g1), 4.0)
    sp.close()
    check("K3 a QUEUED hazard warning whose obstruction has gone before it starts is dropped, never played",
          bool(g1) and g1[0].startswith("dropped") and "started" not in g1, g1)

    sp, got = speaker(), []
    fn = getattr(d, "finish_once_started", lambda f: f)(lambda: True)
    sp.say("Obstacle ahead. Please pause.", priority=d.PRIO_WARNING, protect_s=1.3, still_valid=fn, on_result=got.append)
    wait_for(lambda: "started" in got, 2.0)
    time.sleep(0.3)
    sp.toggle_mute()
    wait_for(lambda: bool(final(got)), 3.0)
    left = sp.proc is not None and sp.proc.poll() is None
    sp.close()
    check("K4 mute still stops a started hazard warning at once; no player left", bool(final(got))
          and final(got)[0].startswith("cut:") and not left, (got, left))

    sp, g1, g2 = speaker(), [], []
    sp.say("Obstacle ahead. Please pause.", priority=d.PRIO_WARNING, protect_s=1.3,
           still_valid=getattr(d, "finish_once_started", lambda f: f)(lambda: True), on_result=g1.append)
    wait_for(lambda: "started" in g1, 2.0)
    time.sleep(0.3)
    sp.say("Urgent.", priority=d.PRIO_URGENT, protect_s=1.3, on_result=g2.append)
    wait_for(lambda: "started" in g2, 3.0)
    sp.close()
    check("K5 an urgent warning still interrupts a started hazard warning", "started" in g2 and bool(final(g1)), (g1, g2))

    sp, got = speaker(PLAIN, "60"), []
    sp.max_warn_play_s = 0.8
    sp.say("Obstacle ahead. Please pause.", priority=d.PRIO_WARNING, protect_s=0.3,
           still_valid=getattr(d, "finish_once_started", lambda f: f)(lambda: True), on_result=got.append)
    wait_for(lambda: bool(final(got)), 4.0)
    sp.close()
    check("K6 the playback limit still applies to a started hazard warning (stuck player stopped, reported failed)",
          bool(final(got)) and final(got)[0].startswith("failed:stuck"), got)

    s = open(os.path.join(B.ROOT, "detect_demo.py")).read()
    i = s.find("hz.track_active(pid, time.monotonic())")
    ctx = s[max(0, i - 260):i]
    # v9.13: was "... (and only that call)" with exactly 2 occurrences. C1 (owner 2026-11-22) opts in the sensor and the
    # existing-filter warnings as well: the definition plus three callers.
    check("K7 (changed in v9.13) the main loop's hazard-layer speech call opts in; so do the sensor and filter calls",
          i >= 0 and "finish_once_started(" in ctx and s.count("finish_once_started(") == 4, ctx[-200:])


for name, fn in (("S status cases", s_cases), ("S6 real player", s_real_player), ("S7 layer", s_layer),
                 ("K keep cases", k_cases)):
    attempt(name + " could not run on this build", fn)
B.finish(fails)
