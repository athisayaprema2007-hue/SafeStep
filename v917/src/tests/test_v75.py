#!/usr/bin/env python3
"""v7.5 PROTOTYPE checks. SIMULATED: no sound is played (speech = 'sleep' stand-in, keep-alive = a file),
no camera, no Bluetooth changes, no ESP32 (a virtual serial port). Proves logic and recovery behaviour;
it does not prove what a listener hears."""
import os  # noqa: F811
import _buildroot  # v9.2 F7: the build under test
import json
import os
import pty
import signal
import subprocess
import sys
import tempfile
import threading
import time

P = _buildroot.ROOT
sys.path.insert(0, P)
sys.path.insert(0, os.path.join(P, "buddy"))
sys.path.insert(0, os.path.join(P, "esp32"))
import detect_demo as d            # noqa: E402
import numpy as np                 # noqa: E402

fails = 0
T = tempfile.mkdtemp(prefix="v75test_")


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{info}]"), flush=True)
    fails += 0 if cond else 1


# ---- 1. audio keep-alive ---------------------------------------------------------------------------------
raw = os.path.join(T, "ka.raw")
ka = d.AudioKeepAlive(-66.0, cmd=["sh", "-c", f"cat > {raw}"], log=lambda m: None)
time.sleep(2.05)
ka.close()
time.sleep(0.3)
x = np.frombuffer(open(raw, "rb").read(), np.int16)
rate = len(x) / 2.0
check(f"1a keep-alive streams continuously ({rate:.0f} samples/s, expected ~16000)", 14000 < rate < 19000, rate)
peak_db = 20 * np.log10(max(1, np.abs(x).max()) / 32767)
check(f"1b keep-alive is quiet: peak {peak_db:.1f} dBFS (<= -65), never digital silence (rms {x.std():.1f})",
      peak_db <= -65 and x.std() > 3, (peak_db, x.std()))
ka2 = d.AudioKeepAlive(-66.0, cmd=["sh", "-c", "head -c 3200 > /dev/null"], log=lambda m: None)
time.sleep(3.5)
ka2.close()
check(f"1c keep-alive restarts its stream when it ends ({ka2.restarts} restarts in 3.5 s, with back-off)",
      1 <= ka2.restarts <= 4, ka2.restarts)

flag = {"on": False}
raw2 = os.path.join(T, "ka2.raw")
ka4 = d.AudioKeepAlive(-66.0, cmd=["sh", "-c", f"cat >> {raw2}"], log=lambda m: None, wanted=lambda: flag["on"])
time.sleep(1.0)
n_muted = os.path.getsize(raw2) if os.path.exists(raw2) else 0
flag["on"] = True
time.sleep(1.2)
n_on = os.path.getsize(raw2)
flag["on"] = False
time.sleep(0.6)
n_off0 = os.path.getsize(raw2)
time.sleep(1.0)
n_off1 = os.path.getsize(raw2)
ka4.close()
check(f"1d keep-alive plays NOTHING while muted ({n_muted} bytes), streams when the voice is on, stops on mute",
      n_muted == 0 and n_on > 20000 and n_off1 == n_off0, (n_muted, n_on, n_off0, n_off1))

# ---- 2. speaking state file + warning priority with keep-alive running ------------------------------------
sf = os.path.join(T, "speaking.json")
ka3 = d.AudioKeepAlive(-66.0, cmd=["sh", "-c", "cat > /dev/null"], log=lambda m: None)
sp = d.Speaker("v", 0, 0, 1.5, cmd_for=lambda text: ["sleep", "1.0"], speaking_file=sf)
sp.say("long status message", priority=d.PRIO_STATUS)
time.sleep(0.3)
s1 = json.load(open(sf))
t0 = time.monotonic()
sp.say("Very close", priority=d.PRIO_URGENT)
while ("say", "Very close") not in sp.log and time.monotonic() - t0 < 2:
    time.sleep(0.002)
lat = (time.monotonic() - t0) * 1000
check(f"2a urgent still interrupts with the keep-alive stream running ({lat:.0f} ms, simulated)",
      ("interrupt", "Very close") in sp.log and lat < 300, sp.log)
check("2b 'speaking' file says speaking during an utterance", s1.get("speaking") is True, s1)
time.sleep(2.6)                    # urgent (1 s), then the interrupted status message is said again (1 s)
s2 = json.load(open(sf))
check("2c 'speaking' file says finished afterwards, with the end time", s2.get("speaking") is False
      and time.monotonic() - s2["t_mono"] < 1.0, s2)
sp.close()
ka3.close()

# unmute callback
spu = d.Speaker("v", 0, 0, 1.5, cmd_for=lambda text: ["sleep", "0.1"])
spu.muted = True
called = []
spu.on_unmute = lambda: called.append(1)
spu.toggle_mute()
check("2d unmuting calls the 'voice on + problems' announcement", called == [1])
spu.close()

# ---- 3. Bluetooth speaker recovery (fake pactl/bluetoothctl, nothing real is changed) ----------------------
calls = []


class R:
    def __init__(self, out=""):
        self.stdout = out


def fake_run_missing(cmd, **kw):
    calls.append(cmd)
    if cmd[:3] == ["pactl", "list", "short"]:
        return R("1\talsa_output.platform-sound.analog-stereo\tmodule\ts16le\tRUNNING\n")
    return R()


aw = d.AudioWatch(prefer="bluez", bt_device="50:5E:5C:19:C3:E1", reconnect_s=15, start=False, run=fake_run_missing)
r1 = aw.recover(now=100.0)
r2 = aw.recover(now=105.0)
r3 = aw.recover(now=116.0)
bt = [c for c in calls if c[0] == "bluetoothctl"]
check("3a speaker missing: asks BlueZ to reconnect the paired speaker, at most every 15 s",
      len(bt) == 2 and bt[0] == ["bluetoothctl", "connect", "50:5E:5C:19:C3:E1"] and r2 is None, (r1, r2, r3, bt))
calls.clear()


def fake_run_back(cmd, **kw):
    calls.append(cmd)
    if cmd[:3] == ["pactl", "list", "short"]:
        return R("1\talsa_output.platform-sound.analog-stereo\tm\ts\tRUNNING\n"
                 "5\tbluez_sink.50_5E_5C_19_C3_E1.a2dp_sink\tm\ts\tIDLE\n")
    return R()


aw2 = d.AudioWatch(prefer="bluez", bt_device="50:5E:5C:19:C3:E1", start=False, run=fake_run_back)
r = aw2.recover(now=0.0)
check("3b speaker back but not the default: it is made the default output again",
      ["pactl", "set-default-sink", "bluez_sink.50_5E_5C_19_C3_E1.a2dp_sink"] in calls, (r, calls))
aw3 = d.AudioWatch(prefer=None, start=False, run=fake_run_missing)
check("3c without a preferred output nothing is changed", aw3.recover() is None)

vcalls = []


def fake_vol(cmd, **kw):
    vcalls.append(cmd)
    return R()


av = d.AudioWatch(prefer="bluez", start=False, run=fake_vol, volume_pct=80)
av.sink, av.ok = "bluez_sink.X.a2dp_sink", True
first = av.apply_volume()
again = av.apply_volume()
av.ok = False
av._was_ok_sink = None                   # (what _run does while the speaker is gone)
av.ok = True
back = av.apply_volume()
sets = [c for c in vcalls if c[:2] == ["pactl", "set-sink-volume"]]
check("3d volume set to 80 % at start-up and again after a reconnection, never in between",
      first and again is None and back and len(sets) == 2 and sets[0][-1] == "80%", (first, again, back, sets))

# ---- 4. microphone feedback mask --------------------------------------------------------------------------
import buddy as B                  # noqa: E402
em = B.EchoMask(sf, tail_s=0.6, t_open=time.monotonic() - 0.01)
d.write_json_atomic(sf, {"speaking": True, "t_mono": time.monotonic(), "prio": 2})
m1 = em.masked(time.monotonic())
d.write_json_atomic(sf, {"speaking": False, "t_mono": time.monotonic(), "prio": 2})
m2 = em.masked(time.monotonic())
time.sleep(0.7)
m3 = em.masked(time.monotonic())
check("4a mic ignores audio while SafeStep speaks and for 0.6 s after, then listens again",
      m1 and m2 and not m3, (m1, m2, m3))
d.write_json_atomic(sf, {"speaking": False, "t_mono": time.monotonic(), "prio": 1})   # e.g. the "Listening." cue
time.sleep(0.05)
em2 = B.EchoMask(sf, tail_s=0.6)                                                       # mic opens after it ended
check("4c speech that ended BEFORE the mic opened is not masked (the cue must not cut the user's first words)",
      not em2.masked(time.monotonic()))
check("4b no speaking file -> mic not masked (buddy keeps working without the demo)",
      not B.EchoMask(os.path.join(T, "none.json")).masked(time.monotonic()))

# ---- 5. ESP32 feed: reset back-off on garbled data (virtual serial port, no ESP32 touched) -------------------
import sensor_feed as SF           # noqa: E402
master, slave = pty.openpty()
port = os.ttyname(slave)
st_path = os.path.join(T, "sensors.json")
feed = subprocess.Popen([sys.executable, "-u", os.path.join(P, "esp32", "sensor_feed.py"), "--port", port,
                         "--state", st_path, "--log-dir", T, "--stuck-s", "0.5", "--max-resets", "3",
                         "--max-reset-wait", "1.5", "--print-every", "100"],
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
stop_noise = threading.Event()


def noise():
    rng = np.random.default_rng(0)
    while not stop_noise.is_set():
        try:
            os.write(master, rng.integers(128, 255, 200).astype(np.uint8).tobytes())   # garbage, no newline
        except OSError:
            break
        time.sleep(0.05)


th = threading.Thread(target=noise, daemon=True)
th.start()
time.sleep(6.5)
stop_noise.set()
payload = "SS,v=1,t=T,seq=1,up=1000,d1=-1,d2=-1,d3=250,d4=-1,h1=OK,h2=OK,h3=OK,h4=OK,dv=1,dmin=250,w=0,wr=0,mo=0,a=NONE"
line = f"{payload}*{SF.checksum(payload):02X}\n".encode()
for _ in range(8):                 # valid lines keep coming (0.2 s apart) until the feed is stopped
    os.write(master, line)
    time.sleep(0.2)
feed.send_signal(signal.SIGTERM)
out = feed.communicate(timeout=5)[0]
resets = [l for l in out.split("valid data again")[0].splitlines() if "resetting ESP32" in l]
check(f"5a garbled data: {len(resets)} resets then it stops resetting (max 3), instead of every 6 s forever",
      len(resets) == 3 and "stopping resets" in out, out[-600:])
st = json.load(open(st_path))
check("5b valid data afterwards is accepted again (front sensor 250 mm)", st["sensors"]["3"]["mm"] == 250
      and "problem" not in st, st.get("problem"))

# ---- 6. supervisor: crash, hang, voice state kept, failed mode (fake demo, no camera, no sound) -------------
fake = os.path.join(T, "fake_demo.py")
open(fake, "w").write('''
import json, os, sys, time
hb, mode_file = sys.argv[1], sys.argv[2]
muted = "--start-muted" in sys.argv
t0 = time.monotonic(); n = 0
while True:
    mode = open(mode_file).read().strip() if os.path.exists(mode_file) else "ok"
    if mode == "crash" and time.monotonic() - t0 > 1.5:
        os.remove(mode_file); sys.exit(3)
    if mode == "crashloop" and time.monotonic() - t0 > 0.3:
        sys.exit(4)
    if mode == "hang" and time.monotonic() - t0 > 1.5:
        os.remove(mode_file); time.sleep(3600)
    if mode == "unmute":
        muted = False
    n += 1
    tmp = hb + ".tmp"
    json.dump({"t_mono": time.monotonic(), "pid": os.getpid(), "frames": n, "voice": "muted" if muted else "on"},
              open(tmp, "w")); os.replace(tmp, hb)
    time.sleep(0.2)
''')
hb = os.path.join(T, "hb.json")
mode = os.path.join(T, "mode")
sup = subprocess.Popen([sys.executable, "-u", os.path.join(P, "supervisor.py"), "--no-buddy", "--no-sensors",
                        "--no-speak", "--start-muted", "--heartbeat", hb, "--status", os.path.join(T, "status.json"),
                        "--lock", os.path.join(T, "sup.lock"), "--log-dir", T, "--hang-s", "3",
                        "--startup-grace", "10", "--max-fails", "3",
                        "--demo-cmd", f"{sys.executable} -u {fake} {hb} {mode}"],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
time.sleep(2.5)
pid1 = json.load(open(hb))["pid"]
open(mode, "w").write("unmute")
time.sleep(1.0)
os.remove(mode)
open(mode, "w").write("crash")
time.sleep(6)
h = json.load(open(hb))
check("6a demo crash -> restarted automatically, and the voice stays ON as it was before the crash",
      h["pid"] != pid1 and h["voice"] == "on", h)
pid2 = h["pid"]
open(mode, "w").write("hang")
time.sleep(9)
h = json.load(open(hb))
check("6b demo hang (heartbeat stops) -> killed and restarted", h["pid"] != pid2 and h["frames"] > 0, h)
second = subprocess.run([sys.executable, os.path.join(P, "supervisor.py"), "--lock", os.path.join(T, "sup.lock"),
                         "--no-speak", "--log-dir", T], capture_output=True, text=True, timeout=10)
check("6c a second supervisor refuses to start (one instance only)", "already running" in second.stderr,
      second.stderr[-200:])
open(mode, "w").write("crashloop")
time.sleep(22)
os.remove(mode)
time.sleep(1)
sup.send_signal(signal.SIGTERM)
out = sup.communicate(timeout=15)[0]
rec = [float(l.split("frames again ")[1].split(" s")[0]) for l in out.splitlines() if "RECOVERED demo" in l]
check(f"6d recovery times measured (fake demo): {rec}", len(rec) >= 2 and max(rec[:2]) < 6, out[-800:])
check("6e repeated crashes -> FAILED mode and the spoken 'stopped working, do not rely on it' message",
      "FAILED mode" in out and "stopped working" in out, out[-800:])
check("6f 'SafeStep restarting' is announced when the voice was on", "SafeStep restarting" in out, out[-800:])
check("6g supervisor stops its children on TERM", "stopping SafeStep" in out and "stopped" in out.splitlines()[-1])
left = subprocess.run(["pgrep", "-f", fake], capture_output=True, text=True).stdout.strip()
check("6h no fake demo left running", not left, left)

spr = d.Speaker("v", 0, 0, 1.5, cmd_for=lambda text: ["sleep", "1.0"])
spr.say("SafeStep ready.", priority=d.PRIO_STATUS)
time.sleep(0.3)
spr.say("Obstacle ahead", priority=d.PRIO_WARNING, protect_s=1.3)
time.sleep(0.2)
spr.say("buddy answer", priority=d.PRIO_STATUS, audio_file="/nonexistent.wav")   # Buddy reply (has audio)
time.sleep(0.3)
spr.say("Obstacle ahead", priority=d.PRIO_URGENT)
time.sleep(3.5)
spr.close()
said = [t_ for e, t_ in spr.log if e == "say"]
check("2e 'SafeStep ready.' cut by a warning is said again AFTER it; a Buddy reply is not resumed",
      said.count("SafeStep ready.") == 2 and said.index("Obstacle ahead") < len(said) - 1 - said[::-1].index("SafeStep ready.")
      and ("resume", "SafeStep ready.") in spr.log and not any(e == "resume" and t_ == "buddy answer" for e, t_ in spr.log),
      spr.log)

# ---- 7. Piper voice for warnings: never waits, falls back to espeak ---------------------------------------
import voice_cache as VC           # noqa: E402
ph = VC.phrases(d.COCO[:80], "Warning,")
check(f"7a phrase list covers warnings, urgent (with lead-in), status and supervisor ({len(ph)} phrases)",
      all(p in ph for p in ("Obstacle ahead", "Possible obstacle: chair", "Warning, Camera disconnected",
                            "SafeStep ready.", "SafeStep restarting.", "Warning, Very close, front sensor.")))
tmpc = os.path.join(T, "vcache")
vcx = VC.VoiceCache([], cache_dir=tmpc, voice=os.path.join(T, "no-voice.onnx"), log=lambda m: None)
t0 = time.perf_counter()
r = vcx.get("Obstacle ahead")
dt = (time.perf_counter() - t0) * 1000
check(f"7b a phrase that is not rendered returns at once ({dt:.2f} ms) so espeak speaks it without delay",
      r is None and dt < 5 and vcx.fallbacks == 1, (r, dt))
ready = [p for p in ph if VC.cached(p)]
check(f"7c on this Jetson all phrases are pre-rendered ({len(ready)}/{len(ph)})", len(ready) == len(ph))
calls = []
spv = d.Speaker("v", 0, 0, 1.5, cmd_for=lambda text: (calls.append(text), ["sleep", "0.2"])[1])
spv.wav_for = lambda text: (calls.append("wav:" + text), None)[1]
spv.say("Obstacle ahead", priority=d.PRIO_WARNING)
time.sleep(0.5)
spv.close()
check("7e assembled messages match the demo's wording exactly (so they are pre-rendered)",
      VC.startup_text(["distance sensors"]) == d.voice_text_startup(["distance sensors"]) in ph
      and VC.unmute_text(["distance sensors", "Camera disconnected"])
      == d.voice_text_unmute(["distance sensors", "Camera disconnected"]) in ph)
sw = d.Speaker("v", 0, 0, 1.5, cmd_for=lambda text: ["sleep", "0.3"])
sw.wav_for, sw.wav_wait_s = (lambda text: None), 1.5
sw.say("new status sentence", priority=d.PRIO_STATUS)
time.sleep(0.2)
t0 = time.monotonic()
sw.say("Obstacle ahead", priority=d.PRIO_WARNING, protect_s=1.3)
while ("say", "Obstacle ahead") not in sw.log and time.monotonic() - t0 < 3:
    time.sleep(0.005)
lat = (time.monotonic() - t0) * 1000
time.sleep(9.5)
sw.close()
said = [t_ for e, t_ in sw.log if e == "say"]
check(f"7f a status message waiting for Buddy's voice never delays a warning (warning started {lat:.0f} ms after)",
      lat < 300 and said[:1] == ["Obstacle ahead"] and ("old_voice", "Obstacle ahead") in sw.log
      and ("deferred", "new status sentence") in sw.log
      and "new status sentence" not in said and ("no_buddy_audio", "new status sentence") in sw.log,   # v9.2: owner 2026-11-15
      (lat, sw.log))
check("7d the Speaker asks the voice cache for every phrase and falls back when it has none",
      "wav:Obstacle ahead" in calls and "Obstacle ahead" in calls, calls)

print("\nNOTE: simulated; no sound, camera, Bluetooth change or ESP32 involved.")
_buildroot.finish(fails)
