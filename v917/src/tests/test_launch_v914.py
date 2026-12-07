#!/usr/bin/env python3
"""INTEGRATION check of the launch configuration (v9.14). It exercises what the launcher really starts:
  1. asks the supervisor for its own component commands (`supervisor.py --dry-run`, the same options start.sh passes);
  2. runs the demo's real main() with EXACTLY that demo command (saved frames stand in for the camera, no window);
  3. starts Buddy with EXACTLY the supervisor's Buddy command;
  4. sends Buddy a button event ("status") and checks that the reply ARRIVES IN THE DEMO'S SPEECH QUEUE
     (the demo logs "BUDDY -> speech queue ..."), and that Buddy did not report "cannot reach the demo's speech socket".
The demo runs --start-muted, so nothing is audible. No camera (frames of the saved evaluation recording are read, none
written), no microphone (no push-to-talk is sent; Buddy opens the microphone only for one). GPU engines are loaded.
Skipped, with a SKIP line, where the saved frames or the engines are not available.
Run:  SAFESTEP_BUILD=<build folder> python3 test_launch_v914.py        (v9.11 - v9.13 FAIL N1, N3, N4)"""
import os
import signal
import subprocess
import sys
import time

import _buildroot as B

B.use()
import voice_cache  # noqa: E402,F401  (a module of the build under test, so that its provenance is recorded)

ROOT = B.ROOT
fails = 0
CLIP = os.environ.get("SAFESTEP_TEST_CLIP") or os.path.expanduser("~/safestep/eval_recordings/placements_20261115-111232")


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{str(info)[:460]}]"), flush=True)
    fails += 0 if cond else 1


def running():
    out = subprocess.run(["pgrep", "-af", r"safestep/[^ /]+/(supervisor|detect_demo|buddy/buddy)\.py"],
                         stdout=subprocess.PIPE, text=True).stdout
    return [l for l in out.splitlines() if "pgrep" not in l]


def main():
    dry = subprocess.run([sys.executable, os.path.join(ROOT, "supervisor.py"), "--dry-run", "--depth", "--start-muted",
                          "--hazard-speak", "--sink-volume", "100"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True).stdout
    comp = {l.split(":", 1)[0].replace("COMPONENT ", "").strip(): l.split(":", 1)[1].split()
            for l in dry.splitlines() if l.startswith("COMPONENT ")}
    demo, buddy = comp.get("demo", []), comp.get("buddy", [])
    if buddy and buddy[-1] == "--llm-url":
        buddy.append("")                                     # the launcher passes an empty URL; the printed line loses it
    check("N1 the launcher's own demo command contains the Buddy link, the sensors with their speech, hazard speech "
          "and the muted start", all(x in demo for x in ("--buddy", "--sensors", "--sensor-voice", "--hazard-speak",
                                                         "--start-muted")), " ".join(demo)[-260:])
    check("N2 the launcher starts Buddy and the sensor feed as separate components",
          bool(buddy) and any("buddy.py" in x for x in buddy) and "sensor_feed" in comp, list(comp))
    if not os.path.isfile(os.path.join(CLIP, "000000.jpg")):
        print(f"SKIP N3-N5: no saved frames at {CLIP}", flush=True)
        return
    if running():
        check("N3 nothing of SafeStep is running before the launch check (it would share the sockets)", False, running())
        return
    i = next(k for k, x in enumerate(demo) if x.endswith("detect_demo.py"))
    # the harness of the build this test file sits in, running the code of the build UNDER TEST with that build's arguments
    env = dict(os.environ, SAFESTEP_HARNESS_EXACT_ARGS="1", PYTHONDONTWRITEBYTECODE="1", SAFESTEP_BUILD=ROOT)
    dlog = open("/tmp/launch_check_demo.log", "w")
    blog = open("/tmp/launch_check_buddy.log", "w")
    d = subprocess.Popen([sys.executable, "-u", os.path.join(B.TESTS, "main_harness.py"), CLIP, "0", "900"]
                         + demo[i + 1:], stdout=dlog, stderr=subprocess.STDOUT, env=env, cwd=B.TESTS)
    b = None
    try:
        t0 = time.monotonic()
        text = lambda p: open(p, errors="replace").read()   # noqa: E731
        while time.monotonic() - t0 < 60 and "STARTUP" not in text("/tmp/launch_check_demo.log") and d.poll() is None:
            time.sleep(0.5)
        dl = text("/tmp/launch_check_demo.log")
        check("N3 the demo, started with the launcher's exact command, opens its Buddy link (speech-queue socket)",
              "buddy link: listening on" in dl and os.path.exists("/tmp/safestep/say.sock"),
              [l for l in dl.splitlines() if "buddy" in l.lower() or "STARTUP" in l][:6])
        b = subprocess.Popen(buddy, stdout=blog, stderr=subprocess.STDOUT, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        t0 = time.monotonic()
        while time.monotonic() - t0 < 40 and "buddy ready" not in text("/tmp/launch_check_buddy.log") and b.poll() is None:
            time.sleep(0.5)
        subprocess.run([sys.executable, os.path.join(ROOT, "buddy", "buddy_ctl.py"), "status"], stdout=subprocess.DEVNULL)
        t0 = time.monotonic()
        while time.monotonic() - t0 < 25 and "BUDDY -> speech queue" not in text("/tmp/launch_check_demo.log"):
            time.sleep(0.5)
        dl, bl = text("/tmp/launch_check_demo.log"), text("/tmp/launch_check_buddy.log")
        got = [l for l in dl.splitlines() if "BUDDY -> speech queue" in l]
        check("N4 Buddy's reply to a 'status' button event ARRIVES in the demo's shared speech queue",
              bool(got) and "cannot reach the demo's speech socket" not in bl,
              (got[:2], [l for l in bl.splitlines() if "cannot reach" in l or "ready" in l][:3]))
        check("N5 the voice stayed muted throughout (nothing was audible): the queued reply is marked 'voice muted' and "
              "no phrase was started", (not got or "voice muted" in got[0]) and " SAY \"" not in dl,
              (got[:1], [l for l in dl.splitlines() if " SAY \"" in l][:2]))
    finally:
        for p in (b, d):
            if p is not None and p.poll() is None:
                p.send_signal(signal.SIGTERM)
        for p in (b, d):
            if p is not None:
                try:
                    p.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    p.kill()
        dlog.close()
        blog.close()
    time.sleep(1.0)
    check("N6 nothing is left running after the check", not running(), running())


try:
    main()
except Exception as e:  # noqa: BLE001
    check("launch check could not run", False, f"{type(e).__name__}: {e}")
B.finish(fails)
