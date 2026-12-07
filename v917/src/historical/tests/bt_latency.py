#!/usr/bin/env python3
"""v7.5: measure the REAL warning delay through WILLEN (announce first; plays ONE phrase).
Plays "Obstacle ahead" exactly as the prototype does (Piper WAV via the Speaker, keep-alive on) and records at the
same time (1) the Bluetooth sink monitor = what the Jetson sent, (2) the webcam microphone = what came out of WILLEN
into the room. Both recordings are put on the Jetson's monotonic clock from their chunk arrival times.
Reports: say() -> sent (Jetson), sent -> heard (Bluetooth + speaker + air + mic), and say() -> heard (total).
Refuses unless --confirm-volume matches the current output volume (+-2 %).
usage: bt_latency.py --confirm-volume 80"""
import argparse
import os
import re
import subprocess
import sys
import threading
import time
import wave

import numpy as np

sys.path.insert(0, os.path.expanduser("~/safestep/proto_v75"))
import detect_demo as d     # noqa: E402
import voice_cache          # noqa: E402

FS = 16000
MIC = "alsa_input.usb-Sonix_Technology_Co.__Ltd._Lenovo_FHD_Webcam_Audio_SN0001-02.analog-stereo"
ap = argparse.ArgumentParser()
ap.add_argument("--confirm-volume", type=int, required=True)
ap.add_argument("--text", default="Obstacle ahead")
a = ap.parse_args()

sink = subprocess.run(["pactl", "get-default-sink"], capture_output=True, text=True).stdout.strip()
pct = [int(x) for x in re.findall(r"(\d+)%", subprocess.run(["pactl", "get-sink-volume", sink],
                                                           capture_output=True, text=True).stdout)]
if not pct or abs(pct[0] - a.confirm_volume) > 2:
    sys.exit(f"NOT PLAYED: output {sink} is at {pct} %, not the confirmed {a.confirm_volume} %")
if subprocess.run(["pgrep", "-f", "pacat .*safestep-keepalive"], capture_output=True).returncode == 0:
    sys.exit("NOT PLAYED: SafeStep's own keep-alive is running (is SafeStep unmuted?)")
wav = voice_cache.cached(a.text)
if not wav:
    sys.exit(f"NOT PLAYED: {a.text!r} is not pre-rendered")
print(f"output {sink} at {pct[0]} %; mic {MIC.split('.')[1][:30]}...", flush=True)


class Rec:
    def __init__(self, dev):
        self.p = subprocess.Popen(["parec", "-d", dev, f"--rate={FS}", "--channels=1", "--format=s16le",
                                   "--latency-msec=10"], stdout=subprocess.PIPE)
        self.chunks, self.n = [], 0
        self.offsets = []                       # arrival - samples_so_far/FS  (min = best clock offset)
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            b = self.p.stdout.read(320)          # 10 ms
            if not b:
                break
            t = time.monotonic()
            self.chunks.append(b)
            self.n += len(b) // 2
            self.offsets.append(t - self.n / FS)

    def stop(self):
        self.p.terminate()
        time.sleep(0.2)
        x = np.frombuffer(b"".join(self.chunks), np.int16).astype(np.float32)
        return x, min(self.offsets)             # sample i was captured at about t0 + i/FS


def env(x):
    return np.array([np.sqrt(np.mean(x[i:i + 160] ** 2)) for i in range(0, len(x) - 160, 160)])   # 10 ms


ka = d.AudioKeepAlive(-66.0, log=lambda m: None)   # as the prototype runs while the voice is on
time.sleep(6.0)
mon, mic = Rec(sink + ".monitor"), Rec(MIC)
time.sleep(2.0)
sp = d.Speaker("English (America)+f3", -40, -10, 3.0)
sp.wav_for = voice_cache.cached
t_say = time.monotonic()
sp.say(a.text, priority=d.PRIO_WARNING)
time.sleep(0.3)
while sp.current_prio is not None:
    time.sleep(0.02)
time.sleep(1.5)
xm, t0m = mon.stop()
xc, t0c = mic.stop()
sp.close()
ka.close()

out = os.path.expanduser(f"~/safestep/logs/v75_audio_ab/latency_{time.strftime('%H%M%S')}")
for name, x in (("monitor", xm), ("mic", xc)):
    with wave.open(f"{out}_{name}.wav", "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(FS); w.writeframes(x.astype(np.int16).tobytes())

em, ec = env(xm), env(xc)
# monitor onset (digital, clean)
i_m = int(np.argmax(em > 300))
t_sent = t0m + i_m * 0.01
# mic: noise floor from the 1.5 s before say(); onset = first 10 ms above max(6x floor, 1200) after t_sent - 0.1
# (15:33 run: the mic-open click hit full scale in the first 70 ms, and WILLEN's speech reached the mic at only
# 2-3x the room level, so a fixed 1200 threshold found nothing) -> skip the first 0.3 s, threshold from the room
pre = ec[30: max(31, int((t_say - t0c) / 0.01) - 5)]
floor = float(np.median(pre)) if len(pre) else 200.0
th = max(1.8 * floor, floor + 150.0)
start = max(30, int((t_sent - 0.1 - t0c) / 0.01))
hot = ec[start:] > th
above = np.where(hot[:-2] & hot[1:-1] & hot[2:])[0]          # 3 consecutive 10 ms frames
# cross-correlation of the envelopes (lag of mic vs monitor on the common clock), 0..1 s
lag_ms = None
if len(em) and len(ec):
    T0 = max(t0m, t0c)
    a_m = em[int((T0 - t0m) / 0.01):]
    a_c = ec[int((T0 - t0c) / 0.01):]
    n = min(len(a_m), len(a_c))
    a_m = np.log1p(a_m[:n]); a_m -= a_m.mean()
    a_c = np.log1p(a_c[:n]); a_c -= a_c.mean()
    best = max(range(0, 100), key=lambda L: float(np.dot(a_m[:n - L], a_c[L:n])))
    lag_ms = best * 10
print(f"Jetson: say() -> first sound sent to WILLEN: {(t_sent - t_say) * 1000:.0f} ms", flush=True)
if len(above):
    t_heard = t0c + (start + above[0]) * 0.01
    print(f"WILLEN: sent -> first sound at the microphone: {(t_heard - t_sent) * 1000:.0f} ms "
          f"(onset method; mic floor {floor:.0f}, threshold {th:.0f}, peak {ec.max():.0f})", flush=True)
    print(f"TOTAL: say() -> heard in the room: {(t_heard - t_say) * 1000:.0f} ms", flush=True)
else:
    print(f"WILLEN: the microphone did not pick the phrase up clearly (floor {floor:.0f}, peak {ec.max():.0f})",
          flush=True)
if lag_ms is not None:
    print(f"cross-check (envelope correlation, monitor -> mic): {lag_ms} ms", flush=True)
import json
json.dump({"t_say": t_say, "t0_monitor": t0m, "t0_mic": t0c, "t_sent": t_sent}, open(out + "_clock.json", "w"))
print(f"saved {out}_monitor.wav, {out}_mic.wav and {out}_clock.json", flush=True)
