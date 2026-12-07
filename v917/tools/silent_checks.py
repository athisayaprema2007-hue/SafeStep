#!/usr/bin/env python3
"""v9.17 silent checks on the Jetson (no camera, no microphone, nothing is played):
  stt     Piper renders test sentences to a file, Vosk recognises them (wake grammar + full model)
  llm     start the local model exactly as the supervisor does, ask questions with a follow-up, time them
  weather one live request (needs internet)
usage: silent_checks.py BUILD stt|llm|weather"""
import io
import json
import os
import subprocess
import sys
import time
import wave

B = os.path.realpath(sys.argv[1])
what = sys.argv[2]
sys.path.insert(0, B)
sys.path.insert(0, os.path.join(B, "buddy"))
import buddy as BD            # noqa: E402
import responders as R        # noqa: E402
import safety                 # noqa: E402
from session import Session   # noqa: E402

if what == "stt":
    import numpy as np
    import vosk
    from piper import PiperVoice
    vosk.SetLogLevel(-1)
    model = vosk.Model(os.path.join(B, "buddy", "models", "vosk-model-small-en-in-0.4"))
    voice = PiperVoice.load(os.path.join(B, "buddy", "voices", "en_US-lessac-medium.onnx"))

    def pcm16k(text):
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            voice.synthesize_wav(text, wf)
        buf.seek(0)
        with wave.open(buf) as wr:
            rate, a = wr.getframerate(), np.frombuffer(wr.readframes(wr.getnframes()), np.int16).astype(np.float32)
        n = int(len(a) * 16000 / rate)
        out = np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a)
        sil = np.zeros(16000, np.float32)
        return np.concatenate([sil * 0.5, out, sil]).astype(np.int16).tobytes()

    def recognise(rec, pcm):
        got = []
        for i in range(0, len(pcm), 3200):
            if rec.AcceptWaveform(pcm[i:i + 3200]):
                got.append(json.loads(rec.Result()))
        got.append(json.loads(rec.FinalResult()))
        text = " ".join(" ".join(g.get("text", "").replace("[unk]", " ").split()) for g in got).strip()
        ws = [w.get("conf", 0) for g in got for w in g.get("result", []) if w.get("word") != "[unk]"]
        return text, (sum(ws) / len(ws) if ws else 0.0)

    try:
        wake = vosk.KaldiRecognizer(model, 16000, json.dumps(BD.WAKE_GRAMMAR))
        wake.SetWords(True)
        print("wake grammar: created")
    except Exception as e:  # noqa: BLE001
        wake = None
        print("wake grammar: NOT available:", e)
    X = ("weather", "find", "guide")
    print("--- asleep (wake grammar): only 'hey buddy' may wake")
    for s in ["hey buddy", "hey buddy.", "hi buddy", "what is the time now", "I think the meeting is on Monday",
              "bye", "everybody is here", "hey, what is that"]:
        wake.Reset()
        t, c = recognise(wake, pcm16k(s))
        print(f"  said {s!r:40} heard {t!r:22} conf {c:.2f} -> {BD.converse_step(False, t, c)[:2]}")
    print("--- awake (full model)")
    for s in ["bye", "bye bye", "goodbye buddy", "okay bye", "what is in front of me", "do you see a chair",
              "can you guide me", "which way should I go", "what is the weather", "what is the weather today",
              "tell me a joke", "what day is it today", "hey buddy what is in front of me", "is there a person",
              "what about tomorrow", "thank you"]:
        free = vosk.KaldiRecognizer(model, 16000)
        free.SetWords(True)
        t, c = recognise(free, pcm16k(s))
        aw, act, q = BD.converse_step(True, t, c)
        print(f"  said {s!r:36} heard {t!r:36} conf {c:.2f} -> {act:6} "
              f"{R.classify(q, None, 1e9, X) if act == 'ask' else ''}")

elif what == "llm":
    llama = os.path.expanduser("~/safestep/third_party/llama.cpp/build/bin/llama-server")
    model = os.path.join(B, "buddy", "models", "qwen2.5-1.5b-instruct-q4_k_m.gguf")
    p = subprocess.Popen(["taskset", "-c", "3-5", "nice", "-n", "15", llama, "-m", model, "-t", "3", "-c", "1024",
                          "-ngl", "0", "--host", "127.0.0.1", "--port", "8081"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = "http://127.0.0.1:8081"
    try:
        import urllib.request
        t0 = time.time()
        while time.time() - t0 < 90:
            try:
                urllib.request.urlopen(url + "/health", timeout=2).read()
                break
            except Exception:  # noqa: BLE001
                time.sleep(1)
        print(f"model server ready after {time.time() - t0:.0f} s")
        sess = Session(max_turns=4)
        for q in ["hello buddy how are you", "my name is anna", "tell me a short joke", "can you explain that joke",
                  "what day is it today", "what is the capital of france", "and what is it famous for",
                  "which way should i walk"]:
            sess.learn_name(q)
            raw, dt, retried = BD.ask_model(url, sess, q, 70, 60.0)
            out, info = BD.postprocess(raw, "off")
            sess.note("chat", out, q, True)
            print(f"  Q: {q}\n  A ({dt:.1f} s{', re-asked' if retried else ''}{'; ' + '; '.join(info) if info else ''}): {out}")
    finally:
        p.terminate()
        try:
            p.wait(10)
        except Exception:  # noqa: BLE001
            p.kill()
        print("model server stopped")

elif what == "weather":
    import weather as W
    for q in sys.argv[3:] or ["what is the weather in delhi"]:
        t0 = time.time()
        print(q, "->", W.answer(q, config="/nonexistent"), f"({time.time() - t0:.1f} s)")
