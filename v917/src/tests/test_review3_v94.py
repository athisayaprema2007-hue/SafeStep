#!/usr/bin/env python3
"""Regression cases for the independent review of v9.3 (2026-11-15). No camera, GPU model, microphone or sound.
SAFETY OF THIS TEST: it never executes a launcher that could start or stop SafeStep. A script is run only after its
SOURCE shows the non-starting option / the refusal / the own-directory scoping; otherwise the case fails unexecuted.
Run against any build:  SAFESTEP_BUILD=<build folder> python3 test_review3_v94.py     (v9.3 FAILS the non-controls)
E  entry points select THIS build; a launch check that starts and stops nothing; inherited scripts are set aside
P  the old-voice fallback playback is bounded and interruptible like the primary playback; no player left running
C  failed-warning coverage is revoked for identities waiting in the revival cache too; reports are tied to the attempt"""
import os
import re
import signal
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
ROOT, OWN = B.ROOT, os.path.basename(B.ROOT)


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{str(info)[:360]}]"), flush=True)
    fails += 0 if cond else 1


def attempt(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        check(name, False, f"{type(e).__name__}: {e}")


def src(rel):
    p = os.path.join(ROOT, rel)
    return open(p).read() if os.path.isfile(p) else None


OTHER = re.compile(r"safestep/((?:dev_v\d+|rc_v\d+|proto_v\d+))\b")


def safestep_procs():
    out = subprocess.run(["pgrep", "-af", r"safestep/[^ /]+/(supervisor|detect_demo)\.py"], stdout=subprocess.PIPE, text=True).stdout
    return sorted(l.split()[0] for l in out.splitlines() if "pgrep" not in l)


# ================================================================== E entry points
def e_static():
    bad = []
    for dp, dn, fn in os.walk(ROOT):
        rel = os.path.relpath(dp, ROOT)
        top = rel.split(os.sep)[0]
        if top in ("historical", "logs", "recordings", "voice_cache", "__pycache__") or "__pycache__" in rel or "models" in rel:
            dn[:] = []
            continue
        for f in fn:
            if not f.endswith((".sh", ".py", ".service", ".env")):
                continue
            r = os.path.normpath(os.path.join(rel, f))
            if re.match(r"tests[/\\]make_v\d+\.py$", r) or re.match(r"tests[/\\]test_.*\.py$", r):
                continue            # build scripts name their (read-only) source build; test files are checked by F7a
            for i, line in enumerate(open(os.path.join(dp, f), errors="replace"), 1):
                if line.lstrip().startswith("#"):
                    continue
                for m in OTHER.findall(line):
                    if m == OWN:
                        continue
                    if r == "stop.sh" and "proto_v75/start.sh" in line and "RESTORE" in line.upper():
                        continue    # the one documented exception: the explicit rollback to v7.5
                    bad.append(f"{r}:{i}->{m}")
    check(f"E1 no launcher, tool or config outside historical/ points at another build ({len(bad)} references)", not bad, bad[:12])
    for rel in ("live_check_start.sh", "live_check_stop.sh", "autostart"):
        pass
    left = [rel for rel in ("live_check_start.sh", "live_check_stop.sh", "autostart") if os.path.exists(os.path.join(ROOT, rel))]
    check("E2 inherited live-check scripts and the RC's autostart files are not presented as this build's",
          not left and os.path.isfile(os.path.join(ROOT, "historical", "README.txt")), f"still at the build root: {left}")
    for rel, what in (("tests/depth_replay.py", "replay tool"), ("tests/main_harness.py", "saved-frame main-loop harness")):
        s = src(rel) or ""
        check(f"E3 the {what} takes its build from its own location, not from a fixed path",
              "__file__" in s and not [m for m in OTHER.findall("\n".join(l for l in s.splitlines() if not l.lstrip().startswith("#"))) if m != OWN],
              [l.strip()[:110] for l in s.splitlines() if OTHER.search(l) and not l.lstrip().startswith("#")][:3])


attempt("E static", e_static)


def e_start():
    s = src("start.sh") or ""
    supported = "--check" in s and "NOTHING STARTED" in s
    if not supported:
        check("E4 start.sh has a launch check that starts and stops nothing (NOT executed: the script has no such option; "
              f"it sets P to {re.findall(r'^P=(.*)$', s, re.M)[:1]})", False, "start.sh --check not available")
        return
    before = safestep_procs()
    r = subprocess.run(["bash", os.path.join(ROOT, "start.sh"), "--check", "--start-muted"], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True, timeout=60)
    after = safestep_procs()
    out = r.stdout
    ok = (r.returncode == 0 and f"BUILD {ROOT}" in out and f"{ROOT}/supervisor.py" in out and f"{ROOT}/detect_demo.py" in out
          and "NOTHING STARTED" in out and before == after)
    check("E4 start.sh --check names THIS build's supervisor and demo, prints their hashes, starts and stops nothing",
          ok, (r.returncode, before, after, out[-400:]))
    check("E5 the launch check shows image saving off, new-layer speech off and the muted start",
          "--start-muted" in out and "--hazard-speak" not in out.split("DEMO COMMAND")[-1] and "--snapshots" not in out.split("DEMO COMMAND")[-1]
          and "sha256" in out, out[-500:])


attempt("E start.sh --check", e_start)


def e_supervisor():
    s = src("supervisor.py") or ""
    if "--dry-run" not in s:
        check("E6 the supervisor can print the demo command without starting anything (NOT executed: no --dry-run)", False)
        return
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run([sys.executable, os.path.join(ROOT, "supervisor.py"), "--dry-run", "--depth", "--start-muted",
                            "--log-dir", os.path.join(tmp, "logs"), "--lock", os.path.join(tmp, "x", "sup.lock"),
                            "--heartbeat", os.path.join(tmp, "hb.json"), "--status", os.path.join(tmp, "st.json")],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=30, env=dict(os.environ, HOME=os.environ["HOME"]))
        made = os.listdir(tmp)
        check("E6 supervisor --dry-run prints this build's demo command and creates no lock, log or state file",
              r.returncode == 0 and f"{ROOT}/detect_demo.py" in r.stdout and "--start-muted" in r.stdout and not made,
              (r.returncode, made, r.stdout[-300:]))


attempt("E supervisor --dry-run", e_supervisor)


def e_stop():
    s = src("stop.sh") or ""
    code = "\n".join(l for l in s.splitlines() if not l.lstrip().startswith("#"))
    scoped = ("$0" in code or "BASH_SOURCE" in code) and not [m for m in OTHER.findall(
        "\n".join(l for l in code.splitlines() if "proto_v75/start.sh" not in l)) if m != OWN]
    if not scoped:
        check("E7 stop.sh stops THIS build's processes only (NOT executed: it is not scoped to its own folder; it targets "
              f"{sorted(set(OTHER.findall(code)))})", False)
        return
    if safestep_procs():
        check("E7 stop.sh scoping (skipped: a SafeStep process is running; the test will not signal anything)", False, safestep_procs())
        return
    mine = subprocess.Popen(["bash", "-c", f'exec -a "python3 -u {ROOT}/supervisor.py --test-dummy" sleep 40'])
    other = subprocess.Popen(["bash", "-c", f'exec -a "python3 -u {os.path.dirname(ROOT)}/dev_v00/supervisor.py --test-dummy" sleep 40'])
    time.sleep(0.5)
    r = subprocess.run(["bash", os.path.join(ROOT, "stop.sh"), "--quiet"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
    time.sleep(0.5)
    a, b = mine.poll() is not None, other.poll() is None
    for p in (mine, other):
        if p.poll() is None:
            p.kill()
    check("E7 stop.sh stops a process of THIS build and leaves another build's process running", a and b,
          f"own stopped: {a}; other still running: {b}; output: {r.stdout[-200:]}")


attempt("E stop.sh scope", e_stop)

# ================================================================== P fallback playback
W1, W2 = "Obstacle ahead. Please pause.", "Obstacle on your left. Please pause."


def good_wav():
    p = os.path.join(tempfile.mkdtemp(), "ok.wav")
    with wave.open(p, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(b"\x00\x00" * 4000)
    return p


def final(got):
    return [g for g in got if g != "started"]


def wait_for(pred, timeout):
    t0 = time.monotonic()
    while not pred() and time.monotonic() - t0 < timeout:
        time.sleep(0.01)
    return pred()


def fallback_speaker(old_cmd):
    wav = good_wav()
    sp = d.Speaker("v", 0, 0, 5.0, cmd_for=lambda text: list(old_cmd))
    sp.wav_for = lambda text: wav
    sp.wav_peek = sp.wav_for
    sp.use_files, sp.file_cmd = True, (lambda path: ["sh", "-c", "exit 1"])     # the file player fails at once
    return sp


def p_stuck():
    sp = fallback_speaker(["sleep", "60"])                 # ... and the old-voice fallback never exits
    sp.max_warn_play_s = 0.6
    g1, g2 = [], []
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=1.3, on_result=lambda s, g=g1: g.append(s))
    time.sleep(0.3)
    sp.say(W2, priority=d.PRIO_WARNING, protect_s=1.3, on_result=lambda s, g=g2: g.append(s))
    time.sleep(0.2)
    sp.file_cmd = lambda path: ["sleep", "0.3"]            # from now on the file player works (for the second warning)
    wait_for(lambda: bool(final(g1)), 3.0)
    st1 = final(g1)[0] if final(g1) else "none (still only 'started')"
    check("P1 a stuck OLD-VOICE fallback is stopped at the playback limit and reported failed", st1.startswith("failed:stuck"), g1)
    wait_for(lambda: "completed" in g2, 4.0)
    check("P2 control: the warning queued behind it then plays to the end", g2 == ["started", "completed"], g2)
    left = sp.proc is not None and sp.proc.poll() is None
    sp.close()
    check("P3 no player process is left running", not left)


attempt("P stuck fallback", p_stuck)


def p_replace():
    sp = fallback_speaker(["sleep", "2.0"])                # v9.7: a fallback "clip" of 2 s (was: never ending)
    g1a, g2a = [], []
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=1.3, on_result=lambda s, g=g1a: g.append(s))
    time.sleep(0.3)
    sp.say(W2, priority=d.PRIO_WARNING, protect_s=1.3, on_result=lambda s, g=g2a: g.append(s))
    sp.file_cmd = lambda path: ["sleep", "0.3"]
    wait_for(lambda: bool(final(g1a)), 4.0)
    st1 = final(g1a)[0] if final(g1a) else "none"
    wait_for(lambda: "completed" in g2a, 3.0)
    sp.close()
    # v9.7: the expectation was "takes over after the protected part" (cut). Policy changed by the owner.
    check("P4 (policy changed in v9.7) during the fallback, a waiting equal-priority warning does NOT take over: the "
          "fallback plays to its end (completed), then the waiting warning plays (as in primary playback)",
          st1 == "completed" and g2a == ["started", "completed"], (g1a, g2a))
    sp = fallback_speaker(["sleep", "60"])
    g1b = []
    valid = [True]
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=1.3, still_valid=lambda: valid[0], on_result=lambda s, g=g1b: g.append(s))
    time.sleep(0.4)
    valid[0] = False                                       # the obstacle has gone
    wait_for(lambda: bool(final(g1b)), 4.0)
    left = sp.proc is not None and sp.proc.poll() is None
    sp.close()
    check("P5 during the fallback, speech for an obstacle that has gone is cut after the protected part; no player left",
          bool(final(g1b)) and final(g1b)[0].startswith("cut:") and not left, (g1b, left))
    sp = fallback_speaker(["sleep", "0.3"])
    g1c = []
    sp.say(W1, priority=d.PRIO_WARNING, protect_s=1.3, on_result=lambda s, g=g1c: g.append(s))
    wait_for(lambda: bool(final(g1c)), 3.0)
    sp.close()
    check("P6 control: a working old-voice fallback completes and is reported completed, logged as old voice",
          g1c == ["started", "completed"] and ("old_voice", W1) in sp.log, (g1c, sp.log))


attempt("P fallback interruptible", p_replace)

# ================================================================== C coverage and the revival cache
STILL = (0.0, 0.0)
BOX = [560, 340, 720, 480]


def run_layer(seconds, props_fn, baseline_fn, hook=None):
    h = hl.HazardShadow(1280, 720)
    h.set_speech(True, True, 100.0)
    out, latest = [], None
    for i in range(int(seconds * 15)):
        now = 100.0 + i / 15.0
        t = now - 100.0
        if i % 3 == 0:
            latest = {"seq": i, "t_cap": now - 0.05, "shift": STILL,
                      "props": [{"box": list(b), "z": z, "in_path": True} for b, z in props_fn(t)], "info": {}}
        if hook:
            hook(h, t, out)
        base, alert = baseline_fn(t)
        for dd in h.update(now, STILL, STILL, base, alert, latest, "ok", frame=None):
            out.append((round(t, 2), dd["kind"], dd["ptrack"]))
    return out, h


def c_cache():
    props = lambda t: [(BOX, 4.0)] if (t < 2.5 or t >= 5.5) else []          # noqa: E731  hidden 2.5-5.5 s

    def base(t):
        if t >= 2.5:
            return [], None                                # the existing filter's track 101 is gone too
        b = [{"id": 101, "label": "obstacle (no label)", "box": list(BOX), "inside": True, "alerted": t >= 1.0, "decision": ""}]
        a = {"id": 101, "label": "obstacle (no label)", "box": list(BOX), "attempt": 1} if 1.0 <= t < 1.06 else None
        return b, a

    def tell(result):
        def hook(h, t, out):
            if t >= 4.5 and not getattr(h, "_told", False):
                h._told = True
                h._n_live = len(h.tracks)
                h.baseline_delivery(101, result, 100.0 + t)
        return hook
    o, h = run_layer(9.0, props, base, hook=tell("undone"))
    check("C1 coverage inherited, object hidden (identity in the revival cache), the existing warning then fails, the "
          f"object returns -> revived WITHOUT the stale coverage and warned by the hazard layer (live tracks at report: {getattr(h, '_n_live', '?')})",
          len(o) == 1 and o[0][0] >= 5.5 and h.ids["revived"] >= 1 and h.n["errors"] == 0, (o, h.ids))
    o, h = run_layer(9.0, props, base, hook=tell("delivered"))
    check("C2 control: same sequence but the existing warning was delivered -> revived, no repeat",
          len(o) == 0 and h.ids["revived"] >= 1, (o, h.ids))


attempt("C revival cache", c_cache)


def c_attempt():
    props = lambda t: [(BOX, 4.0)]                                           # noqa: E731

    def base(t):
        alerted = (1.0 <= t < 1.5) or t >= 2.0
        b = [{"id": 101, "label": "obstacle (no label)", "box": list(BOX), "inside": True, "alerted": alerted, "decision": ""}]
        a = None
        if 1.0 <= t < 1.06:
            a = {"id": 101, "label": "obstacle (no label)", "box": list(BOX), "attempt": 1}
        if 2.0 <= t < 2.06:
            a = {"id": 101, "label": "obstacle (no label)", "box": list(BOX), "attempt": 2}
        return b, a

    def hook(h, t, out):
        if t >= 1.5 and not getattr(h, "_a", False):
            h._a = True
            h.baseline_delivery(101, "undone", 100.0 + t, attempt=1)
        if t >= 3.0 and not getattr(h, "_b", False):
            h._b = True
            h.baseline_delivery(101, "undone", 100.0 + t, attempt=1)       # a LATE report about the first attempt
    o, h = run_layer(8.0, props, base, hook=hook)
    check("C3 a late 'not delivered' report for attempt 1 does not revoke the coverage given by attempt 2", len(o) == 0, o)

    def hook2(h, t, out):
        if t >= 3.0 and not getattr(h, "_b", False):
            h._b = True
            h.baseline_delivery(101, "undone", 100.0 + t, attempt=2)
    o, h = run_layer(8.0, props, base, hook=hook2)
    check("C4 a 'not delivered' report for attempt 2 does revoke it", len(o) == 1 and o[0][0] >= 3.0, o)


attempt("C attempt", c_attempt)


def c_filter():
    W, H = 1280, 720
    P = d.COCO.index("person")
    cor = d.Corridor("0.30,0.70,0.42,0.58,0.45", W, H)
    f, t, al = d.ObstacleFilter(cor, min_gap=0.0), [100.0], []

    def feed(seconds):
        for _ in range(int(seconds / 0.04)):
            a = f.update([(520, 120, 800, 719, P, 0.9)], t[0])
            t[0] += 0.04
            if a:
                al.append((round(t[0] - 100.0, 2), a.id, f.attempt_of(a.id)))
    feed(1.0)
    r = f.delivery(al[0][1], "dropped:stale", t[0], attempt=al[0][2] + 5)
    feed(2.0)
    n_wrong = len(al)
    r2 = f.delivery(al[0][1], "dropped:stale", t[0], attempt=al[0][2])
    feed(2.0)
    check("C5 existing filter: a speech report for another attempt is ignored; the right attempt's failure undoes the alert",
          r is None and n_wrong == 1 and r2 == "undone" and len(al) == 2 and al[1][2] != al[0][2], (r, n_wrong, r2, al))


attempt("C filter attempt", c_filter)

B.finish(fails)
