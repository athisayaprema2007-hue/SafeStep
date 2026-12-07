#!/usr/bin/env python3
"""End-of-speech detection and recognition speed, measured without a microphone: Piper renders each question,
the audio is fed to Vosk at real-time pace, and the time from the true end of the speech to the finished sentence is
measured for (a) the recogniser's own rule and (b) the 0.8 s "no new word" rule. usage: eos_probe.py BUILD"""
import io
import json
import os
import sys
import time
import wave

import numpy as np
import vosk
from piper import PiperVoice

B = os.path.realpath(sys.argv[1])
vosk.SetLogLevel(-1)
model = vosk.Model(os.path.join(B, "buddy", "models", "vosk-model-small-en-in-0.4"))
voice = PiperVoice.load(os.path.join(B, "buddy", "voices", "en_US-lessac-medium.onnx"))
QS = ["introduce yourself", "what is the capital of japan", "how do i make a cup of tea",
      "what is the weather in chennai", "why is the sky blue"]


def pcm16k(text):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        voice.synthesize_wav(text, wf)
    buf.seek(0)
    with wave.open(buf) as wr:
        rate, a = wr.getframerate(), np.frombuffer(wr.readframes(wr.getnframes()), np.int16).astype(np.float32)
    n = int(len(a) * 16000 / rate)
    out = np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a)
    loud = np.where(np.abs(out) > 500)[0]
    out = out[:loud[-1] + 1]                          # cut Piper's own trailing silence: speech ends at the end
    return np.concatenate([np.zeros(8000), out]).astype(np.int16).tobytes(), (8000 + len(out)) / 16000.0


def run(pcm, speech_s, rule):
    rec = vosk.KaldiRecognizer(model, 16000)
    rec.SetWords(True)
    data = pcm + bytes(32000 * 4)                     # 4 s of silence after the speech
    t0, last, t_part, cpu = time.monotonic(), "", None, 0.0
    for i in range(0, len(data), 3200):
        due = t0 + (i + 3200) / 32000.0               # real-time pacing: this chunk exists only now
        time.sleep(max(0.0, due - time.monotonic()))
        c0 = time.monotonic()
        fin = rec.AcceptWaveform(data[i:i + 3200])
        if not fin and rule is not None:
            pt = json.loads(rec.PartialResult()).get("partial", "")
            if pt != last:
                last, t_part = pt, time.monotonic()
            elif pt and time.monotonic() - t_part >= rule:
                fin = True
                json.loads(rec.FinalResult())
        cpu += time.monotonic() - c0
        if fin:
            return time.monotonic() - t0 - speech_s, cpu / ((i + 3200) / 32000.0)
    return None, cpu / (len(data) / 32000.0)


print(f"{'question':34} {'recogniser rule':>16} {'0.8 s rule':>11} {'CPU share of real time':>24}")
A, Bb = [], []
for q in QS:
    pcm, s = pcm16k(q)
    a, load = run(pcm, s, None)
    b, _ = run(pcm, s, 0.8)
    A.append(a)
    Bb.append(b)
    print(f"{q:34} {('%.2f s' % a) if a is not None else 'none in 4 s':>16} {('%.2f s' % b) if b is not None else '-':>11} "
          f"{load * 100:>22.0f} %")
ok = [x for x in A if x is not None]
print(f"mean: recogniser rule {sum(ok) / max(1, len(ok)):.2f} s, 0.8 s rule {sum(Bb) / len(Bb):.2f} s")
