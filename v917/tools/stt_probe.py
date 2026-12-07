#!/usr/bin/env python3
"""Silent probe (no microphone, nothing played): Piper renders sentences to memory, Vosk (full model) recognises them,
and the build's router says where each would go. usage: stt_probe.py BUILD "sentence" ..."""
import io
import json
import os
import sys
import wave

import numpy as np
import vosk
from piper import PiperVoice

B = os.path.realpath(sys.argv[1])
sys.path.insert(0, B)
sys.path.insert(0, os.path.join(B, "buddy"))
import responders as R  # noqa: E402
import weather as W     # noqa: E402

vosk.SetLogLevel(-1)
model = vosk.Model(os.path.join(B, "buddy", "models", "vosk-model-small-en-in-0.4"))
voice = PiperVoice.load(os.path.join(B, "buddy", "voices", "en_US-lessac-medium.onnx"))
X = ("weather", "find", "guide")
last = None
for s in sys.argv[2:]:
    if s == "--after-weather":
        last = "weather"
        continue
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        voice.synthesize_wav(s, wf)
    buf.seek(0)
    with wave.open(buf) as wr:
        rate, a = wr.getframerate(), np.frombuffer(wr.readframes(wr.getnframes()), np.int16).astype(np.float32)
    n = int(len(a) * 16000 / rate)
    out = np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a)
    pcm = np.concatenate([np.zeros(8000), out, np.zeros(16000)]).astype(np.int16).tobytes()
    rec = vosk.KaldiRecognizer(model, 16000)
    got = []
    for i in range(0, len(pcm), 3200):
        if rec.AcceptWaveform(pcm[i:i + 3200]):
            got.append(json.loads(rec.Result()).get("text", ""))
    got.append(json.loads(rec.FinalResult()).get("text", ""))
    t = " ".join(g for g in got if g).strip()
    it = R.classify(t, last, 5.0, X)
    print(f"said {s!r}\n   heard {t!r} -> {it}" + (f" city={W.parse_city(t)!r}" if it == "weather" else ""))
