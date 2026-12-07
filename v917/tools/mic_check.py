#!/usr/bin/env python3
"""Microphone check for the wake phrase (v9.17). Captures N seconds into memory only (nothing is written to disk),
prints the loudness per second and what the WAKE GRAMMAR hears (it can only output wake words or [unk]).
usage: mic_check.py BUILD [seconds]"""
import json
import os
import subprocess
import sys

import numpy as np
import vosk

B = os.path.realpath(sys.argv[1])
SEC = int(sys.argv[2]) if len(sys.argv) > 2 else 9
sys.path.insert(0, os.path.join(B, "buddy"))
sys.path.insert(0, B)
import buddy as BD  # noqa: E402

src = subprocess.run("pactl list short sources | grep -m1 Webcam | cut -f2", shell=True, capture_output=True,
                     text=True).stdout.strip()
p = subprocess.Popen(["parec", "--format=s16le", "--rate=16000", "--channels=1", "--latency-msec=50",
                      "--device=" + src], stdout=subprocess.PIPE)
pcm = p.stdout.read(16000 * 2 * SEC)
p.terminate()
a = np.frombuffer(pcm, np.int16).astype(np.float32)
print("source:", src)
print("rms per second:", [int(np.sqrt(np.mean(a[i:i + 16000] ** 2))) for i in range(0, len(a) - 15999, 16000)],
      "peak:", int(np.abs(a).max()))
vosk.SetLogLevel(-1)
model = vosk.Model(os.path.join(B, "buddy", "models", "vosk-model-small-en-in-0.4"))
for gain in (1, 4):
    rec = vosk.KaldiRecognizer(model, 16000, json.dumps(BD.WAKE_GRAMMAR))
    rec.SetWords(True)
    q = np.clip(a * gain, -32768, 32767).astype(np.int16).tobytes()
    got = []
    for i in range(0, len(q), 3200):
        if rec.AcceptWaveform(q[i:i + 3200]):
            got.append(json.loads(rec.Result()))
    got.append(json.loads(rec.FinalResult()))
    for g in got:
        if g.get("text"):
            ws = [(w["word"], round(w["conf"], 2)) for w in g.get("result", [])]
            t = " ".join(w for w, _ in ws if w != "[unk]")
            c = [c for w, c in ws if w != "[unk]"]
            print(f"gain x{gain}: wake grammar heard {ws} -> step {BD.converse_step(False, t, sum(c) / len(c) if c else 0.0)[:2]}")
    if not any(g.get("text") for g in got):
        print(f"gain x{gain}: wake grammar heard nothing")
