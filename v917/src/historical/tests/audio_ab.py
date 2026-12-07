#!/usr/bin/env python3
"""v7.5 listening check, ONE phrase per run (owner is sound-sensitive: announce each run first).
Plays "Obstacle ahead" with the real SafeStep voice on the current output after 8 s of quiet, either without
(--keepalive off) or with (--keepalive on) the -66 dBFS keep-alive, and records the Bluetooth sink's monitor
(exactly what the Jetson sent, before Bluetooth/speaker) to logs/v75_audio_ab/.
Refuses to play unless --confirm-volume equals the current output volume (+-2 %), read right before playing.
usage: audio_ab.py --keepalive off|on --confirm-volume N [--text "Obstacle ahead"]"""
import argparse
import os
import re
import subprocess
import sys
import time
import wave

import numpy as np

sys.path.insert(0, os.path.expanduser("~/safestep/proto_v75"))
import detect_demo as d   # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--keepalive", choices=("off", "on"), required=True)
ap.add_argument("--confirm-volume", type=int, required=True)
ap.add_argument("--text", default="Obstacle ahead")
ap.add_argument("--quiet-s", type=float, default=8.0)
ap.add_argument("--voice", choices=("espeak", "piper"), default="espeak")
a = ap.parse_args()

sink = subprocess.run(["pactl", "get-default-sink"], capture_output=True, text=True).stdout.strip()
vol = subprocess.run(["pactl", "get-sink-volume", sink], capture_output=True, text=True).stdout
pct = [int(x) for x in re.findall(r"(\d+)%", vol)]
if not pct or abs(pct[0] - a.confirm_volume) > 2:
    sys.exit(f"NOT PLAYED: output {sink} is at {pct} %, not the confirmed {a.confirm_volume} %")
if subprocess.run(["pgrep", "-f", "pacat .*safestep-keepalive"], capture_output=True).returncode == 0:
    sys.exit("NOT PLAYED: another keep-alive is running (is SafeStep unmuted?)")
if a.voice == "piper":
    import voice_cache
    if not voice_cache.cached(a.text):
        sys.exit(f"NOT PLAYED: {a.text!r} is not pre-rendered")
print(f"output {sink} at {pct[0]} %; voice {a.voice}; keep-alive {a.keepalive}; quiet {a.quiet_s:.0f} s first",
      flush=True)

out_dir = os.path.expanduser("~/safestep/logs/v75_audio_ab")
os.makedirs(out_dir, exist_ok=True)
stem = os.path.join(out_dir, time.strftime(f"%H%M%S_{a.voice}_keepalive_{a.keepalive}"))
ka = d.AudioKeepAlive(-66.0, log=lambda m: print(m, flush=True)) if a.keepalive == "on" else None
time.sleep(a.quiet_s)
rec = subprocess.Popen(["parec", "-d", sink + ".monitor", "--rate=16000", "--channels=1", "--format=s16le",
                        "--latency-msec=20"], stdout=subprocess.PIPE)
time.sleep(0.5)
sp = d.Speaker("English (America)+f3", -40, -10, 3.0)          # the demo's voice, volume and rate
if a.voice == "piper":
    sp.wav_for = voice_cache.cached                             # exactly what the demo plays
t_say = time.monotonic()
sp.say(a.text, priority=d.PRIO_WARNING)
time.sleep(0.3)
while sp.current_prio is not None:
    time.sleep(0.05)
time.sleep(0.8)
rec.terminate()
pcm = rec.stdout.read()
sp.close()
if ka:
    ka.close()
x = np.frombuffer(pcm[: len(pcm) // 2 * 2], np.int16).astype(np.float32)
with wave.open(stem + ".wav", "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(x.astype(np.int16).tobytes())
env = np.array([np.sqrt(np.mean(x[i:i + 160] ** 2)) for i in range(0, len(x) - 160, 160)])   # 10 ms
speech = np.where(env > 300)[0]
if len(speech):
    on, off = speech[0] * 0.01 - 0.5, speech[-1] * 0.01 - 0.5
    print(f"sent to the speaker: speech from +{on:.2f} s to +{off:.2f} s after say() ({off - on:.2f} s); "
          f"floor before speech rms {env[:max(1, speech[0] - 5)].mean():.1f}", flush=True)
else:
    print("sent to the speaker: NO speech found on the monitor", flush=True)
print(f"saved {stem}.wav", flush=True)
