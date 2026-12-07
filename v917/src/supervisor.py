#!/usr/bin/env python3
"""SafeStep v7.5 PROTOTYPE supervisor: starts and watches every SafeStep process, restarts what fails.

- One instance only (lock file). Stops children cleanly on TERM/INT (TERM, then KILL after 5 s).
- Components: ESP32 sensor feed, obstacle demo, buddy (deterministic commands; conversation model only
  with --chat). Each is restarted when it exits, with back-off 1, 2, 5, 10, 30 s.
- The demo is also restarted when it HANGS: its heartbeat file (written every second, also while the
  camera is disconnected) older than --hang-s.
- Silence must not mean "nothing ahead": when the demo dies or hangs and the voice was on, the supervisor
  says "SafeStep restarting" at once (spd-say, independent of the demo). If the demo fails more than
  --max-fails times in 5 minutes, it says "SafeStep has stopped working. Do not rely on it." every 30 s
  and keeps trying once a minute.
- The voice state survives a restart: a demo that was unmuted comes back unmuted.
- The ESP32's own buzzer does not depend on any of this (it decides on the ESP32 itself).
usage: supervisor.py [--start-muted] [--no-buddy] [--chat] [--no-sensors] [--log-dir DIR]
"""
import argparse
import fcntl
import json
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.expanduser("~")
BACKOFF = [1, 2, 5, 10, 30]


def ts():
    t = time.time()
    return time.strftime("%H:%M:%S", time.localtime(t)) + f".{int((t % 1) * 1000):03d}"


def log(msg):
    print(f"{ts()} {msg}", flush=True)


def speak(text, args):
    """Independent of the demo: speech-dispatcher directly. Never blocks the supervisor for long."""
    if args.no_speak:
        log(f"(would say) {text}")
        return
    if getattr(args, "demo_mode", False):            # owner 26 Nov: fault messages in the log only
        log(f"(demo mode: NOT said, log only) {text}")
        return
    try:
        sys.path.insert(0, HERE)
        import voice_cache                       # same pre-rendered Piper voice as the demo, if ready
        wav = voice_cache.cached(text)
    except Exception:
        wav = None
    try:
        if wav:
            subprocess.Popen(["paplay", wav], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            log(f"SAID (Piper): {text}")
            return
        subprocess.Popen(["spd-say", "-o", "espeak-ng", "-y", "English (America)+f3", "-i", "-40", "-r", "-10",
                          text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        log(f"SAID: {text}")
    except OSError as e:
        log(f"could not speak ({e})")


class Component:
    def __init__(self, name, cmd, log_dir, heartbeat=None, nice=0, env=None):
        self.name, self.base_cmd, self.heartbeat, self.nice, self.env = name, cmd, heartbeat, nice, env
        self.log_path = os.path.join(log_dir, f"{name}.log")
        self.proc, self.t_start, self.restarts, self.fail_times = None, None, 0, []
        self.next_start, self.state = 0.0, "stopped"

    def start(self, extra=()):
        cmd = list(self.base_cmd) + list(extra)
        if self.nice:
            cmd = ["nice", "-n", str(self.nice)] + cmd
        lf = open(self.log_path, "a", buffering=1)
        lf.write(f"\n===== {ts()} start: {' '.join(cmd)}\n")
        self.proc = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     cwd=HERE, env=self.env, start_new_session=True)
        lf.close()
        self.t_start, self.state = time.monotonic(), "running"
        log(f"started {self.name} (pid {self.proc.pid})")

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def stop(self, why="stop", grace=5.0):
        if not self.alive():
            return
        try:
            os.killpg(self.proc.pid, signal.SIGTERM)
        except OSError:
            pass
        t0 = time.monotonic()
        while self.alive() and time.monotonic() - t0 < grace:
            time.sleep(0.1)
        if self.alive():
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except OSError:
                pass
            log(f"{self.name}: killed after {grace:.0f} s ({why})")
        else:
            log(f"{self.name}: stopped ({why})")


def read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start-muted", action="store_true")
    ap.add_argument("--no-buddy", action="store_true")
    ap.add_argument("--chat", action="store_true", help="also run the conversation model (frozen feature)")
    ap.add_argument("--no-sensors", action="store_true")
    ap.add_argument("--check-log", action="store_true", help="v7.8 DEV checks: also record frames + per-frame decisions")
    ap.add_argument("--depth", action="store_true", help="v7.9 DEV: camera depth estimates, prio shadow log and obstacle proposals (display/log only)")
    ap.add_argument("--bt-device", default="50:5E:5C:19:C3:E1", help="paired Bluetooth speaker (WILLEN)")
    ap.add_argument("--audio-prefer", default="bluez")
    ap.add_argument("--sink-volume", type=int, default=80, help="owner's preferred WILLEN volume (%%)")
    ap.add_argument("--log-dir", default=os.path.join(HOME, "safestep", "logs", time.strftime("v91_%Y%m%d-%H%M%S")))
    ap.add_argument("--heartbeat", default="/dev/shm/safestep_heartbeat.json")
    ap.add_argument("--status", default="/dev/shm/safestep_supervisor.json")
    ap.add_argument("--hang-s", type=float, default=8.0)
    ap.add_argument("--startup-grace", type=float, default=90.0, help="s before a never-started demo counts as hung")
    ap.add_argument("--max-fails", type=int, default=5)
    ap.add_argument("--no-speak", action="store_true", help="tests: log instead of speaking")
    ap.add_argument("--snapshots", default="",
                    help="v9.2 F4: folder for alert snapshots; images are saved ONLY when this is given")
    ap.add_argument("--hazard-speak", action="store_true",
                    help="v9.0 RC: speak the hazard layer's decisions (OFF by default; listening check first)")
    ap.add_argument("--speak-distance", action="store_true",
                    help="v9.16.2: add 'about N metres' to camera obstacle warnings (OFF by default; NOT VALIDATED)")
    ap.add_argument("--distance-scale", type=float, default=1.0,
                    help="v9.16.2: calibration factor for the spoken distance")
    ap.add_argument("--guide", action="store_true",
                    help="v9.17: camera warnings end with 'Move left.' / 'Move right.' when that side looks open "
                         "(OFF by default; NOT VALIDATED)")
    ap.add_argument("--converse", action="store_true",
                    help="v9.17: Buddy listens continuously: 'hey buddy' wakes him, 'bye' sends him to sleep; starts "
                         "the local conversation model (OFF by default)")
    ap.add_argument("--label-log", action="store_true",
                    help="owner 26 Nov: the detector logs every detection (label, confidence) to "
                         "<build>/logs/labels_*.jsonl (OFF by default)")
    ap.add_argument("--demo-mode", action="store_true",
                    help="owner 26 Nov: fault messages are logged, not spoken or shown; Buddy describes the scene "
                         "plainly (OFF by default; demo.sh gives it unless ~/safestep/config/demo_mode says off)")
    ap.add_argument("--demo-cmd", help="tests: replace the demo command (space-separated)")
    ap.add_argument("--lock", default="/tmp/safestep/supervisor.lock")
    ap.add_argument("--dry-run", action="store_true",
                    help="v9.4: print the component commands of THIS build and exit. Starts nothing; creates no lock, "
                         "log or state file")
    a = ap.parse_args()

    if not a.dry_run:
        os.makedirs(os.path.dirname(a.lock), exist_ok=True)
        lockf = open(a.lock, "w")
        try:
            fcntl.flock(lockf, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            sys.exit("another SafeStep supervisor is already running")
        lockf.write(str(os.getpid()))
        lockf.flush()
        os.makedirs(a.log_dir, exist_ok=True)
        try:
            link = os.path.join(HOME, "safestep", "logs", "v75_latest")
            if os.path.dirname(os.path.abspath(a.log_dir)) == os.path.dirname(link) and \
                    (os.path.islink(link) or not os.path.exists(link)):
                if os.path.islink(link):
                    os.unlink(link)
                os.symlink(a.log_dir, link)
        except OSError:
            pass
        log(f"SafeStep supervisor of {os.path.basename(HERE)}{' (depth on)' if a.depth else ''}, logs in {a.log_dir}")

    py = [sys.executable, "-u"]
    comps = []
    if not a.no_sensors:
        comps.append(Component("sensor_feed", py + [os.path.join(HERE, "esp32", "sensor_feed.py"),
                                                    "--print-every", "30"], a.log_dir))
    if a.chat or a.converse:
        llama = os.path.join(HOME, "safestep", "third_party", "llama.cpp", "build", "bin", "llama-server")
        model = os.path.join(HERE, "buddy", "models", "qwen2.5-1.5b-instruct-q4_k_m.gguf")
        comps.append(Component("llm", ["taskset", "-c", "3-5", llama, "-m", model, "-t", "3", "-c", "2048" if a.converse else "1024",
                                       "-ngl", "0", "--host", "127.0.0.1", "--port", "8081"], a.log_dir, nice=15))
    if not a.no_buddy:
        comps.append(Component("buddy", py + [os.path.join(HERE, "buddy", "buddy.py")]
                               + ([] if (a.chat or a.converse) else ["--llm-url", ""])
                               + (["--converse"] if a.converse else [])        # v9.17: nothing added without the flags
                               + (["--guide"] if a.guide else [])
                               + (["--demo-mode"] if a.demo_mode else []), a.log_dir, nice=10))
    demo_cmd = (a.demo_cmd.split() if a.demo_cmd else
                py + [os.path.join(HERE, "detect_demo.py"), "--floor", "--audio-prefer", a.audio_prefer,
                      "--bt-device", a.bt_device, "--heartbeat-file", a.heartbeat, "--sink-volume", str(a.sink_volume)]
                # v9.11 C: sensor readings are spoken.   v9.14 L: this comment sat INSIDE the next line since v9.11 and
                # swallowed the "--buddy" part, so the demo ran without its Buddy link. One option list per line now.
                + ([] if a.no_sensors else ["--sensors", "--sensor-voice"])
                + ([] if a.no_buddy else ["--buddy"])
                + (["--depth", "--depth-log", "--prio-shadow", "--proposals", "--hazard-shadow"] if a.depth else [])
                + (["--hazard-speak"] if a.depth and a.hazard_speak else [])
                + (["--speak-distance", "--distance-scale", f"{a.distance_scale:g}"]
                   if a.depth and a.speak_distance else [])          # v9.16.2: nothing is added without the flag
                + (["--guide"] if a.guide else [])                    # v9.17: nothing is added without the flag
                + (["--buddy-resume"] if a.converse else [])
                + (["--demo-mode"] if a.demo_mode else [])           # 26 Nov: nothing is added without the flag
                + (["--label-log"] if a.label_log else [])
                + (["--record", "--decision-log"] if a.check_log else [])
                + (["--snapshots", a.snapshots] if a.snapshots else []))
    demo = Component("demo", demo_cmd, a.log_dir, heartbeat=a.heartbeat)
    comps.append(demo)
    if a.dry_run:                                    # v9.4 E: say what WOULD run; start nothing
        print(f"DRY RUN supervisor of {HERE}: nothing started, no lock / log / state file created")
        for c in comps:
            extra = ["--start-muted"] if (c is demo and a.start_muted) else []
            print(f"COMPONENT {c.name}: {' '.join(c.base_cmd + extra)}")
        sys.exit(0)

    stop = {"now": False}
    signal.signal(signal.SIGTERM, lambda *x: stop.update(now=True))
    signal.signal(signal.SIGINT, lambda *x: stop.update(now=True))

    voice = "muted" if a.start_muted else "on"
    t_fail_say, demo_down_since, failed_mode = -1e9, None, False
    try:
        os.remove(a.heartbeat)
    except OSError:
        pass

    def demo_extra():
        return ["--start-muted"] if voice == "muted" else []

    for c in comps:
        c.start(demo_extra() if c is demo else ())
        time.sleep(0.5)

    while not stop["now"]:
        now = time.monotonic()
        hb = read_json(a.heartbeat)
        # v9.2 F3: the demo's LAST heartbeat counts even if it has already exited (a mute just before a crash was
        # lost, and the restarted demo came back with the voice on)
        if (hb and demo.proc is not None and hb.get("pid") == demo.proc.pid
                and hb.get("voice") in ("on", "muted")):
            voice = hb["voice"]
        for c in comps:
            problem = None
            if c.state == "running" and not c.alive():
                problem = f"exited with code {c.proc.returncode}"
            elif c is demo and c.alive():
                fresh = hb and hb.get("pid") == c.proc.pid and now - float(hb.get("t_mono", -1e9)) < a.hang_s
                started = hb and hb.get("pid") == c.proc.pid
                if not fresh and (started or now - c.t_start > a.startup_grace):
                    problem = (f"heartbeat {now - float(hb.get('t_mono', -1e9)):.0f} s old (hung)" if started
                               else f"no heartbeat {a.startup_grace:.0f} s after start")
                    c.stop("hung", grace=1.0)        # a frozen process cannot handle TERM: KILL after 1 s
            if problem:
                c.state, c.restarts = "restarting", c.restarts + 1
                c.fail_times = [t for t in c.fail_times if now - t < 300] + [now]
                delay = BACKOFF[min(len(c.fail_times) - 1, len(BACKOFF) - 1)]
                c.next_start = now + delay
                log(f"FAILURE {c.name}: {problem}; restart #{c.restarts} in {delay} s")
                if c is demo:
                    demo_down_since = demo_down_since or now
                    if voice == "on":
                        # short (about 1.3 s): it must end before the restarted demo speaks (2026-11-13 12:48: the
                        # 5 s version was still playing, "SafeStep ready" queued behind it and both were cut)
                        speak("SafeStep restarting.", a)
                    if len(c.fail_times) > a.max_fails:
                        failed_mode = True
                        c.next_start = now + 60
                        log(f"demo failed {len(c.fail_times)} times in 5 minutes: FAILED mode, retry every 60 s")
            if c.state == "restarting" and now >= c.next_start:
                c.start(demo_extra() if c is demo else ())
        if (demo_down_since and demo.t_start > demo_down_since and hb and demo.alive()
                and hb.get("pid") == demo.proc.pid and hb.get("frames", 0) > 0):
            log(f"RECOVERED demo: frames again {now - demo_down_since:.1f} s after the failure was detected")
            demo_down_since = None
            if failed_mode and now - demo.fail_times[-1] > 120:
                failed_mode = False
        if failed_mode and demo_down_since and now - t_fail_say > 30:
            t_fail_say = now
            if voice == "on":
                speak("SafeStep has stopped working. Do not rely on it.", a)
            else:                                    # v9.2 F3: muted means silent, on every speech path
                log("(muted: NOT said) SafeStep has stopped working. Do not rely on it.")
        try:
            tmp = a.status + ".tmp"
            with open(tmp, "w") as f:
                json.dump({"t_mono": now, "pid": os.getpid(), "voice": voice, "failed_mode": failed_mode,
                           "components": {c.name: {"state": c.state, "pid": c.proc.pid if c.proc else None,
                                                   "restarts": c.restarts} for c in comps}}, f)
            os.replace(tmp, a.status)
        except OSError:
            pass
        time.sleep(0.5)

    log("stopping SafeStep")
    for c in reversed(comps):
        c.stop("supervisor stopping")
    try:
        os.remove(a.status)
    except OSError:
        pass
    log("stopped")


if __name__ == "__main__":
    main()
