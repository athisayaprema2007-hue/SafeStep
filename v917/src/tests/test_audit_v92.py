#!/usr/bin/env python3
"""Regression cases for the independent audit of 2026-11-15 (no camera, GPU, microphone or sound).
Run against any build:  SAFESTEP_BUILD=<build folder> python3 test_audit_v92.py    (the builds before v9.2 FAIL)
                        python3 test_audit_v92.py                                     (tests this folder's build)
F1 identity   distinct obstacles at the same x and depth but 350 px apart vertically must not share an identity
F2 area       the "unchanged picture" check must see balanced brightening / darkening; slow camera drift must erase
              the memory; the rule must be OFF by default
F3 mute       a muted supervisor must not speak in FAILED mode; a mute set just before a crash must survive restart
F4 privacy    no image is saved unless asked: --snapshots defaults to empty in the demo and the supervisor
F5 delivery   a decision is not a delivered warning: dropped speech must not leave the hazard marked as warned
F6 urgency    URGENT hazard decisions use the urgent speech priority
F7 tests      no test file points at another build; every test file returns a failing exit status on a failed check"""
import ast
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time

import numpy as np

import _buildroot as B

B.use()
import hazard_layer as hl  # noqa: E402

d = B.load("demo", "detect_demo.py")
fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{str(info)[:300]}]"), flush=True)
    fails += 0 if cond else 1


def attempt(name, fn):
    """A case that cannot even run on this build (missing API) is a failed check, with the reason."""
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        check(name, False, f"{type(e).__name__}: {e}")


STILL = (0.0, 0.0)


def run(script, seconds, setup=None, hook=None):
    """script(t) -> list of (box, z). hook(h, t, decisions) may act between frames. Returns (decisions, layer)."""
    h = hl.HazardShadow(1280, 720)
    if setup:
        setup(h)
    out, latest = [], None
    for i in range(int(seconds * 15)):
        now = 100.0 + i / 15.0
        t = now - 100.0
        if i % 3 == 0:
            latest = {"seq": i, "t_cap": now - 0.05, "shift": STILL,
                      "props": [{"box": list(b), "z": z, "in_path": True} for b, z in script(t)], "info": {}}
        if hook:
            hook(h, t, out)
        for dd in h.update(now, STILL, STILL, [], None, latest, "ok", frame=None):
            out.append((round(t, 2), dd["kind"], dd["ptrack"], dd.get("delivery")))
    return out, h


# ------------------------------------------------------------------ F1 identity
TOP, LOW = [580, 100, 700, 260], [580, 450, 700, 610]
o, h = run(lambda t: [(TOP, 4.0)] if t < 3.0 else [(LOW, 4.0)], 7.0)
check("F1a object replaced by a DIFFERENT one 350 px lower (same x, same depth) -> a second first warning",
      len(o) == 2 and o[0][2] != o[1][2], o)
o, h = run(lambda t: [(TOP, 4.0)] if t < 3.0 else ([] if t < 3.6 else [(LOW, 4.0)]), 8.0)
check("F1b the same replacement after a 0.6 s gap (revival path) -> a second first warning", len(o) == 2, o)
JIT = [[580, 350, 700, 470], [580, 350, 700, 480], [582, 352, 700, 462]]
o, h = run(lambda t: [(JIT[int(t * 5) % 3], 4.0)], 7.0)
check("F1c control: ONE object whose bottom edge jitters by 10-18 px -> still one warning", len(o) == 1, o)

# ------------------------------------------------------------------ F2 announced-area check
check("F2a announced-area suppression is OFF by default", getattr(hl.HazardShadow(1280, 720), "area_on", None) is False,
      getattr(hl.HazardShadow(1280, 720), "area_on", "attribute missing"))


def f2_cancel():
    h = hl.HazardShadow(1280, 720)
    h.area_on = True
    box = [400, 200, 800, 600]
    h._frame = np.full((720, 1280, 3), 100, np.uint8)
    h._area_note(box, 5.0, 100.0)
    f = np.full((720, 1280, 3), 100, np.uint8)
    f[::2, :] = 180                                       # every pixel changes by 80: rows alternate 20 / 180,
    f[1::2, :] = 20                                       # and so do the samples of any even stride
    f[::8, :] = 180
    f[4::8, :] = 20
    h._frame = f
    r = h._area_covered(box, 5.0, 101.0)
    check("F2b every pixel changed by 80 (balanced lighter / darker) -> NOT 'unchanged'", r is None, r)
    g = np.full((720, 1280, 3), 100, np.uint8)
    g[:, 400:600, 2] = 160                                # LOCAL colour change (red up, green down) in the left half
    g[:, 400:600, 1] = 40                                 # of the box, at exactly the same grey level
    h._frame = g
    r = h._area_covered(box, 5.0, 101.0)
    check("F2c colour change at about the same grey level -> NOT 'unchanged'", r is None, r)
    h._frame = np.full((720, 1280, 3), 100, np.uint8)
    check("F2d control: the identical picture -> covered", h._area_covered(box, 5.0, 101.0) is not None)


attempt("F2b/c/d image-change check", f2_cancel)


def f2_drift():
    h = hl.HazardShadow(1280, 720)
    h.area_on = True
    fr = np.full((720, 1280, 3), 100, np.uint8)
    latest = {"seq": 0, "t_cap": 99.95, "shift": STILL, "props": [{"box": [400, 200, 800, 600], "z": 5.0, "in_path": True}],
              "info": {}}
    cum = [0.0, 0.0]
    for i in range(45):                                   # 3 s still: decided and remembered
        now = 100.0 + i / 15.0
        if i % 3 == 0:
            latest = dict(latest, seq=i, t_cap=now - 0.05)
        h.update(now, tuple(cum), STILL, [], None, latest, "ok", frame=fr)
    had = h.area is not None
    for i in range(45, 75):                               # 2 s of slow drift: 1.5 px per frame = 45 px in all
        now = 100.0 + i / 15.0
        cum[0] += 1.5
        if i % 3 == 0:
            latest = dict(latest, seq=i, t_cap=now - 0.05, shift=tuple(cum))
        h.update(now, tuple(cum), (1.5, 0.0), [], None, latest, "ok", frame=fr)
    check("F2e slow camera drift (1.5 px per frame, 45 px in all) erases the announced-area memory",
          had and h.area is None, f"memory existed {had}, still present {h.area is not None}")


attempt("F2e slow drift", f2_drift)

# ------------------------------------------------------------------ F5 delivery acknowledgment
ONE = [580, 350, 700, 470]


def f5_layer():
    def drop_first(h, t, out):
        if len(out) == 1 and not getattr(h, "_t_dropped", False):
            h._t_dropped = True
            h.ack(out[0][2], "dropped:stale")
    o, h = run(lambda t: [(ONE, 4.0)], 8.0, setup=lambda h: h.set_speech(True, True, 100.0), hook=drop_first)
    check("F5a first warning dropped by the speech queue -> the hazard is decided again (not left 'warned')",
          len(o) >= 2 and o[0][2] == o[1][2], o)

    def complete_first(h, t, out):
        if len(out) == 1 and not getattr(h, "_t_done", False):
            h._t_done = True
            h.ack(out[0][2], "started")
            h.ack(out[0][2], "completed")
    o, h = run(lambda t: [(ONE, 4.0)], 8.0, setup=lambda h: h.set_speech(True, True, 100.0), hook=complete_first)
    check("F5b first warning played to the end -> no repeat", len(o) == 1, o)

    def unmute_at_5(h, t, out):
        h.set_speech(True, t >= 5.0, 100.0 + t)
        if len(out) == 2 and not getattr(h, "_t_done", False):
            h._t_done = True
            h.ack(out[1][2], "completed")
    o, h = run(lambda t: [(ONE, 4.0)], 9.0, hook=unmute_at_5)
    check("F5c decided while muted (nothing was heard), still present at unmute -> warned once then, no backlog",
          len(o) == 2 and o[1][0] >= 5.0 and "unspoken" in str(o[0][3]), o)
    o, h = run(lambda t: [(ONE, 4.0)] if t < 3.0 else [], 9.0, hook=unmute_at_5)
    check("F5d decided while muted, GONE before unmute -> nothing is said at unmute", len(o) == 1, o)
    o, h = run(lambda t: [(ONE, 4.0)], 8.0)
    check("F5e shadow mode (new-layer speech off) is unchanged: one logged decision", len(o) == 1, o)


attempt("F5a-e delivery acknowledgment in the hazard layer", f5_layer)


def f5_speaker():
    def mk(dur):
        return d.Speaker("v", 0, 0, 1.5, cmd_for=lambda text: ["sleep", str(dur)])
    got = []
    sp = mk(0.4)
    sp.muted = True
    sp.say("Obstacle ahead. Please pause.", priority=d.PRIO_WARNING, on_result=lambda s: got.append(s))
    sp.close()
    check("F5f the queue reports a warning refused because the voice is muted", got == ["dropped:muted"], got)
    got = []
    sp = mk(0.4)
    sp.say("Obstacle ahead. Please pause.", priority=d.PRIO_WARNING, on_result=lambda s: got.append(s))
    time.sleep(1.0)
    sp.close()
    check("F5g the queue reports 'started' then 'completed' for a warning that played", got == ["started", "completed"], got)
    got = []
    sp = mk(0.4)
    sp.say("gone", priority=d.PRIO_WARNING, still_valid=lambda: False, on_result=lambda s: got.append(s))
    time.sleep(0.6)
    sp.close()
    check("F5h the queue reports a warning dropped because its obstacle is gone", got == ["dropped:invalid"], got)
    got = []
    sp = mk(2.0)
    sp.say("Obstacle ahead. Please pause.", priority=d.PRIO_WARNING, on_result=lambda s: got.append(s))
    time.sleep(0.3)
    sp.say("Camera disconnected", priority=d.PRIO_URGENT)
    time.sleep(0.5)
    sp.close()
    check("F5i the queue reports a warning cut off after 0.3 s as cut, not completed",
          len(got) == 2 and got[0] == "started" and got[1].startswith("cut:"), got)


attempt("F5f-i delivery reports from the speech queue", f5_speaker)

# ------------------------------------------------------------------ F6 urgent priority
attempt("F6a URGENT hazard decisions use the urgent speech priority",
        lambda: check("F6a URGENT hazard decisions use the urgent speech priority, NEW ones the warning priority",
                      d.hazard_priority("urgent") == d.PRIO_URGENT and d.hazard_priority("new") == d.PRIO_WARNING))


def f6_cache():
    B.use()
    import voice_cache
    ph = set(voice_cache.phrases(d.COCO[:80], "Warning,"))
    need = [f"Warning, {d.guidance_text(d.GENERIC, w)}" for w in ("ahead", "left", "right")]
    check("F6b the urgent wording (with its lead-in) is in the pre-rendered phrase list", all(p in ph for p in need),
          [p for p in need if p not in ph])


attempt("F6b urgent phrases", f6_cache)

# ------------------------------------------------------------------ F4 image saving is opt-in


def arg_default(path, flag):
    for node in ast.walk(ast.parse(open(path).read())):
        if (isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "add_argument" and node.args
                and isinstance(node.args[0], ast.Constant) and node.args[0].value == flag):
            for kw in node.keywords:
                if kw.arg == "default":
                    return ast.literal_eval(kw.value) if isinstance(kw.value, ast.Constant) else "<computed>"
            return None
    return "<no such flag>"


v = arg_default(os.path.join(B.ROOT, "detect_demo.py"), "--snapshots")
check("F4a the demo saves no snapshot unless asked (--snapshots defaults to empty)", v == "", repr(v))
src_sup = open(os.path.join(B.ROOT, "supervisor.py")).read()
check("F4b the supervisor has an explicit, default-off --snapshots option and no default snapshot folder",
      arg_default(os.path.join(B.ROOT, "supervisor.py"), "--snapshots") == "" and "safestep/snapshots" not in src_sup,
      arg_default(os.path.join(B.ROOT, "supervisor.py"), "--snapshots"))
src_demo = open(os.path.join(B.ROOT, "detect_demo.py")).read()
check("F4c the start-up log states whether images are being saved", "image saving:" in src_demo)

# ------------------------------------------------------------------ F3 supervisor mute
DUMMY_EXIT = "import sys\nsys.exit(0)\n"
DUMMY_MUTE = r'''
import json, os, sys, time
hb, arglog, marker = sys.argv[1], sys.argv[2], sys.argv[3]
open(arglog, "a").write(" ".join(sys.argv[4:]) + "\n")
def beat(voice):
    tmp = hb + ".tmp"
    json.dump({"t_mono": time.monotonic(), "pid": os.getpid(), "frames": 5, "fps": 15.0, "voice": voice}, open(tmp, "w"))
    os.replace(tmp, hb)
if not os.path.exists(marker):
    open(marker, "w").write("1")
    beat("on")
    time.sleep(1.5)
    beat("muted")              # the wearer mutes ...
    sys.exit(1)                # ... and the demo dies straight away
while True:
    beat("muted" if "--start-muted" in sys.argv else "on")
    time.sleep(0.3)
'''


def supervisor(tmp, demo_cmd, extra, seconds):
    cmd = [sys.executable, "-u", os.path.join(B.ROOT, "supervisor.py"), "--no-speak", "--no-buddy", "--no-sensors",
           "--log-dir", os.path.join(tmp, "logs"), "--heartbeat", os.path.join(tmp, "hb.json"),
           "--status", os.path.join(tmp, "status.json"), "--lock", os.path.join(tmp, "sup.lock"),
           "--demo-cmd", demo_cmd] + extra
    env = dict(os.environ, HOME=tmp)
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env,
                         start_new_session=True)
    time.sleep(seconds)
    os.killpg(p.pid, signal.SIGTERM)
    try:
        out = p.communicate(timeout=10)[0]
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        out = p.communicate()[0]
    return out


def f3():
    with tempfile.TemporaryDirectory() as tmp:
        open(os.path.join(tmp, "exit.py"), "w").write(DUMMY_EXIT)
        out = supervisor(tmp, f"{sys.executable} {os.path.join(tmp, 'exit.py')}", ["--start-muted", "--max-fails", "0"], 5.0)
        failed_mode = "FAILED mode" in out
        said = [l for l in out.splitlines() if "(would say)" in l]
        check("F3a muted supervisor in FAILED mode says nothing", failed_mode and not said,
              f"FAILED mode reached: {failed_mode}; speech: {said[:2]}")
    with tempfile.TemporaryDirectory() as tmp:
        open(os.path.join(tmp, "exit.py"), "w").write(DUMMY_EXIT)
        out = supervisor(tmp, f"{sys.executable} {os.path.join(tmp, 'exit.py')}", ["--max-fails", "0"], 5.0)
        check("F3b control: the UNMUTED supervisor still announces FAILED mode",
              any("(would say) SafeStep has stopped working" in l for l in out.splitlines()), out[-300:])
    with tempfile.TemporaryDirectory() as tmp:
        open(os.path.join(tmp, "mute.py"), "w").write(DUMMY_MUTE)
        arglog = os.path.join(tmp, "args.txt")
        out = supervisor(tmp, f"{sys.executable} {os.path.join(tmp, 'mute.py')} {os.path.join(tmp, 'hb.json')} {arglog} "
                              f"{os.path.join(tmp, 'marker')}", [], 7.0)
        starts = open(arglog).read().splitlines() if os.path.exists(arglog) else []
        check("F3c muted just before a crash -> the restarted demo starts muted",
              len(starts) >= 2 and "--start-muted" not in starts[0] and "--start-muted" in starts[1],
              f"demo starts: {starts}")
        check("F3d ... and the supervisor does not say 'restarting' for it",
              not any("(would say)" in l for l in out.splitlines()), [l for l in out.splitlines() if "would say" in l])


attempt("F3 supervisor mute", f3)

# ------------------------------------------------------------------ F7 test routing and exit status
tests_dir = os.path.join(B.ROOT, "tests")
own = os.path.basename(B.ROOT)
HISTORICAL = {"test_v76.py", "test_ports.py", "test_regress_v80.py"}      # compare / document OLD versions on purpose
bad_route, no_exit = [], []
for fn in sorted(os.listdir(tests_dir)):
    if not (fn.startswith("test_") and fn.endswith(".py")) or fn in HISTORICAL:
        continue
    s = open(os.path.join(tests_dir, fn)).read()
    code = "\n".join(l for l in s.splitlines() if not l.lstrip().startswith("#"))
    other = sorted({m for m in re.findall(r"safestep/((?:dev_v\d+|proto_v75|rc_v90))\b", code) if m != own})
    if other:
        bad_route.append(f"{fn}->{','.join(other)}")
    if "sys.exit(" not in code and "B.finish(" not in code and "_buildroot.finish(" not in code:
        no_exit.append(fn)
check(f"F7a no test file in {own}/tests points at another build", not bad_route, bad_route)
check("F7b every test file can return a failing exit status", not no_exit, no_exit)
rcs = {}
for fn in ("test_hazard_v82.py", "test_identity_v82.py", "test_rc_integration.py", "test_speaker.py", "test_filter.py"):
    p = os.path.join(tests_dir, fn)
    if not os.path.exists(p):
        rcs[fn] = "missing"
        continue
    lines = open(p).read().splitlines()
    k = max(i for i, l in enumerate(lines) if l.startswith("check("))        # a check at top level
    lines.insert(k, 'check("FORCED FAILURE (audit F7c)", False)')
    tmpf = os.path.join(tests_dir, "_tmp_forced_" + fn)
    open(tmpf, "w").write("\n".join(lines) + "\n")
    try:
        r = subprocess.run([sys.executable, tmpf], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=400,
                           env=dict(os.environ, SAFESTEP_BUILD=B.ROOT))
        rcs[fn] = r.returncode
    except Exception as e:  # noqa: BLE001
        rcs[fn] = f"error {e}"
    finally:
        os.remove(tmpf)
check("F7c a forced failing check makes each of five test files exit non-zero",
      all(isinstance(v, int) and v != 0 for v in rcs.values()), rcs)


# ================================================================== PART 2 (owner instructions 2026-11-15 14:30)
# ------------------------------------------------------------------ V1 emergency voice fallback


def v1():
    calls = []
    sp = d.Speaker("v", 0, 0, 1.5, cmd_for=lambda text: (calls.append(text), ["sleep", "0.3"])[1])
    sp.wav_for = lambda text: None                      # Buddy's voice has no file for anything
    sp.wav_peek = sp.wav_for
    t0 = time.monotonic()
    sp.say("Obstacle ahead. Please pause.", priority=d.PRIO_WARNING, protect_s=1.3)
    while ("say", "Obstacle ahead. Please pause.") not in sp.log and time.monotonic() - t0 < 8:
        time.sleep(0.005)
    lat = (time.monotonic() - t0) * 1000
    check(f"V1a obstacle warning with NO Buddy-voice file is spoken at once in the old voice ({lat:.0f} ms), and logged",
          lat < 300 and "Obstacle ahead. Please pause." in calls and ("old_voice", "Obstacle ahead. Please pause.") in sp.log,
          (lat, sp.log))
    time.sleep(0.5)
    t0 = time.monotonic()
    sp.say("Camera disconnected", priority=d.PRIO_URGENT)
    while ("say", "Camera disconnected") not in sp.log and time.monotonic() - t0 < 8:
        time.sleep(0.005)
    lat = (time.monotonic() - t0) * 1000
    check(f"V1b urgent system-failure warning with no file is spoken at once ({lat:.0f} ms), not held",
          lat < 300 and ("old_voice", "Camera disconnected") in sp.log, (lat, sp.log))
    time.sleep(0.5)
    sp.say("A status sentence that was never rendered.", priority=d.PRIO_STATUS)
    time.sleep(6.8)
    sp.close()
    check("V1c a status message with no file is NOT spoken in the old voice",
          "A status sentence that was never rendered." not in calls
          and ("no_buddy_audio", "A status sentence that was never rendered.") in sp.log, (calls, sp.log[-3:]))
    calls2 = []
    sp = d.Speaker("v", 0, 0, 1.5, cmd_for=lambda text: (calls2.append(text), ["sleep", "0.3"])[1])
    import wave as _wave
    _gen = os.path.join(tempfile.mkdtemp(), "generic.wav")
    with _wave.open(_gen, "wb") as _w:                 # a real (silent) WAV: v9.3 validates cached audio
        _w.setnchannels(1)
        _w.setsampwidth(2)
        _w.setframerate(22050)
        _w.writeframes(b"\x00\x00" * 4000)
    sp.wav_for = lambda text: _gen if text == "Obstacle ahead. Please pause." else None
    sp.wav_peek = sp.wav_for
    sp.say("Possible chair on your left. Please pause.", priority=d.PRIO_WARNING, protect_s=1.3)
    time.sleep(0.6)
    sp.close()
    check("V1d a named warning without its file uses the generic phrase in BUDDY's voice, not the old voice",
          not any(e == "old_voice" for e, _ in sp.log) and ("say", "Possible chair on your left. Please pause.") in sp.log,
          sp.log)


attempt("V1 emergency voice fallback", v1)


def v1e():
    sp = d.Speaker("v", 0, 0, 1.5, cmd_for=lambda text: ["sleep", "0.3"])
    sp.wav_for = lambda text: "/nonexistent/generic.wav" if text == "Obstacle ahead. Please pause." else None
    sp.wav_peek = sp.wav_for
    sp.say("Possible chair on your left. Please pause.", priority=d.PRIO_WARNING, protect_s=1.3)
    time.sleep(0.6)
    sp.close()
    check("V1e the substitute's file is missing too -> the warning is still spoken (old voice), never dropped",
          ("say", "Possible chair on your left. Please pause.") in sp.log
          and ("old_voice", "Possible chair on your left. Please pause.") in sp.log
          and not any(e == "no_buddy_audio" for e, _ in sp.log), sp.log)


attempt("V1e unusable substitute", v1e)

# ------------------------------------------------------------------ D1 delivery tracking for the EXISTING warnings


def d1():
    W, H = 1280, 720
    P = d.COCO.index("person")
    cor = d.Corridor("0.30,0.70,0.42,0.58,0.45", W, H)
    det = [(520, 120, 800, 719, P, 0.9)]

    def feed(f, t, seconds, alerts, present=True):
        for _ in range(int(seconds / 0.04)):
            a = f.update(det if present else [], t[0])
            t[0] += 0.04
            if a:
                alerts.append((round(t[0] - 100.0, 2), a.id))

    f, t, al = d.ObstacleFilter(cor, min_gap=0.0), [100.0], []
    feed(f, t, 1.0, al)
    f.delivery(al[0][1], "dropped:stale", t[0])
    feed(f, t, 3.0, al)
    check("D1a existing warning dropped by the speech queue -> the object is alerted again", len(al) == 2, al)
    f, t, al = d.ObstacleFilter(cor, min_gap=0.0), [100.0], []
    feed(f, t, 1.0, al)
    f.delivery(al[0][1], "started", t[0])
    f.delivery(al[0][1], "completed", t[0])
    feed(f, t, 3.0, al)
    check("D1b existing warning played to the end -> no repeat", len(al) == 1, al)
    f, t, al = d.ObstacleFilter(cor, min_gap=0.0), [100.0], []
    feed(f, t, 1.0, al)
    f.delivery(al[0][1], "dropped:muted", t[0])
    feed(f, t, 2.0, al)
    n_muted = len(al)
    f.reevaluate_unspoken(t[0])
    feed(f, t, 2.0, al)
    check("D1c alerted while muted: silent while muted, alerted once when the voice returns and it is still there",
          n_muted == 1 and len(al) == 2, (n_muted, al))
    f, t, al = d.ObstacleFilter(cor, min_gap=0.0), [100.0], []
    feed(f, t, 1.0, al)
    f.delivery(al[0][1], "dropped:muted", t[0])
    feed(f, t, 12.0, al, present=False)
    f.reevaluate_unspoken(t[0])
    feed(f, t, 2.0, al, present=False)
    check("D1d alerted while muted, gone before the voice returns -> nothing afterwards", len(al) == 1, al)
    f, t, al = d.ObstacleFilter(cor, min_gap=0.0), [100.0], []
    feed(f, t, 1.0, al)
    f.delivery(al[0][1], "cut:0.30", t[0])
    feed(f, t, 3.0, al)
    check("D1e existing warning cut off after 0.3 s -> alerted again", len(al) == 2, al)
    f, t, al = d.ObstacleFilter(cor, min_gap=0.0), [100.0], []
    feed(f, t, 4.0, al)
    check("D1f control: with no speech reports at all (replay tools) the filter behaves as before: one alert",
          len(al) == 1, al)


attempt("D1 delivery tracking for existing warnings", d1)

# ------------------------------------------------------------------ S1 slow drift and identity revival


def s1():
    base = [580, 350, 700, 470]

    def run_drift(px_per_frame):
        h = hl.HazardShadow(1280, 720)
        out, latest, cum = [], None, 0.0
        for i in range(int(10 * 15)):
            now = 100.0 + i / 15.0
            t = now - 100.0
            step = px_per_frame if 2.0 <= t < 8.0 else 0.0      # object out of view 2-8 s while the camera drifts
            cum += step
            box = [base[0] + cum, base[1], base[2] + cum, base[3]]   # where the compensated position predicts it
            if i % 3 == 0:
                props = [{"box": box, "z": 4.0, "in_path": True}] if (t < 2.0 or t >= 8.0) else []
                latest = {"seq": i, "t_cap": now - 0.05, "shift": (cum, 0.0), "props": props, "info": {}}
            for dd in h.update(now, (cum, 0.0), (step, 0.0), [], None, latest, "ok", frame=None):
                out.append((round(t, 2), dd["kind"], dd["ptrack"]))
        return out, cum
    o, cum = run_drift(1.5)
    check(f"S1a camera drifted {cum:.0f} px slowly (1.5 px per frame, over 80 px after the track ended) -> NOT revived "
          f"as the same identity (decided again)", len(o) == 2, o)
    o, cum = run_drift(0.0)
    check("S1b control: camera still, same 6 s gap -> revived, no repeat", len(o) == 1, o)
    o, cum = run_drift(0.3)
    check(f"S1c control: camera drifted only {cum:.0f} px -> revived, no repeat", len(o) == 1, o)


attempt("S1 slow drift and identity revival", s1)

# ------------------------------------------------------------------ P1 depth / floor frame pairing


def p1():
    lh = d.LabHistory()
    labs = {}
    for k in range(6):                                   # floor labels every 0.133 s; the camera still until 0.4 s
        tt = 100.0 + k * 0.133
        labs[k] = np.full((8, 8), k, np.uint8)
        lh.add(tt, (0.0 if k < 3 else (k - 2) * 20.0, 0.0), labs[k])
    lab, why = lh.match(100.0 + 2 * 0.133 + 0.03, (0.0, 0.0))
    check("P1a a depth frame is paired with the floor labels captured nearest to it (not the newest)",
          lab is not None and int(lab[0, 0]) == 2, why)
    lab, why = lh.match(100.0 + 5 * 0.133 + 0.5, (60.0, 0.0))
    check("P1b no floor labels within 0.15 s of the depth frame -> rejected", lab is None, why)
    lab, why = lh.match(100.0 + 4 * 0.133, (0.0, 0.0))
    check("P1c labels from the same time but the camera 40 px away -> rejected", lab is None, why)
    check("P1d rejections and pairings are counted", lh.rejected == 2 and lh.matched == 1, (lh.rejected, lh.matched))
    src = open(os.path.join(B.ROOT, "detect_demo.py")).read()
    check("P1e the main loop hands the PAIRED labels (not the newest) to the proposal step",
          "propw.offer(df, fs.lab" not in src and "pair_lab" in src)


attempt("P1 depth / floor pairing", p1)

# ------------------------------------------------------------------ L1 hazard latency measured separately
src = open(os.path.join(B.ROOT, "detect_demo.py")).read()
check("L1 the main loop times hazard processing separately (stages 'hazard' and 'read2hazard')",
      'stage["hazard"]' in src and 'stage["read2hazard"]' in src)

B.finish(fails)
