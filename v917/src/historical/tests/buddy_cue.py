#!/usr/bin/env python3
"""Speak ONE instruction in Buddy's Piper voice on WILLEN for the tape-measured depth check (2026-11-14).
Same loudness as SafeStep's own phrases (voice_cache RMS 1800 / peak 0.5), "Buddy," lead-in (WILLEN clips the
start after idle). Sets WILLEN to 80 % right before playing and refuses above 85 %. Logs the time of every cue to
~/safestep/dev_v77/logs/tape_check_cues.log (the placement windows come from these times).
usage: buddy_cue.py "text" [--tag NAME]"""
import io
import os
import subprocess
import sys
import time
import wave

import numpy as np

SINK = "bluez_sink.50_5E_5C_19_C3_E1.a2dp_sink"
VOICE = os.path.expanduser("~/safestep/dev_v74/buddy/voices/en_US-lessac-medium.onnx")
LOG = os.path.expanduser("~/safestep/dev_v77/logs/tape_check_cues.log")
RMS, PEAK = 1800.0, 0.5

text = sys.argv[1]
tag = sys.argv[sys.argv.index("--tag") + 1] if "--tag" in sys.argv else "-"
sinks = subprocess.run(["pactl", "list", "short", "sinks"], capture_output=True, text=True).stdout
if SINK not in sinks:
    sys.exit("REFUSED: WILLEN is not available as a speaker (no bluez sink); nothing played")
subprocess.run(["pactl", "set-sink-volume", SINK, "80%"], check=True)
vol = subprocess.run(["pactl", "get-sink-volume", SINK], capture_output=True, text=True).stdout
pcts = [int(x.rstrip("%")) for x in vol.split() if x.endswith("%")]
if not pcts or max(pcts) > 85:
    sys.exit(f"REFUSED: WILLEN volume reads {pcts}; nothing played")

from piper import PiperVoice  # noqa: E402
v = PiperVoice.load(VOICE)
buf = io.BytesIO()
with wave.open(buf, "wb") as wf:
    v.synthesize_wav("Buddy, " + text, wf)
buf.seek(0)
with wave.open(buf) as wr:
    rate = wr.getframerate()
    a = np.frombuffer(wr.readframes(wr.getnframes()), np.int16).astype(np.float32)
g = min(RMS / (float(a.std()) or 1.0), PEAK * 32767 / max(1.0, float(np.abs(a).max())))
out = np.clip(a * g, -32767, 32767).astype(np.int16)
p = "/tmp/buddy_cue.wav"
with wave.open(p, "wb") as ww:
    ww.setnchannels(1)
    ww.setsampwidth(2)
    ww.setframerate(rate)
    ww.writeframes(out.tobytes())


def stamp():
    t = time.time()
    return time.strftime("%H:%M:%S", time.localtime(t)) + f".{int((t % 1) * 1000):03d}"


t0 = stamp()
subprocess.run(["paplay", "-d", SINK, p], check=True)
t1 = stamp()
os.makedirs(os.path.dirname(LOG), exist_ok=True)
with open(LOG, "a") as f:
    f.write(f"{t0} {t1} {tag} vol={max(pcts)}% {text}\n")
print(f"played {t0} -> {t1} at {max(pcts)} %: Buddy, {text}")
