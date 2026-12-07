#!/usr/bin/env python3
"""v7.5: replay the owner's saved questions (2026-11-13 01:06-01:13) with the microphone-feedback mask.

For each saved recording: the microphone-open time comes from the buddy log ("cue ... -> microphone opens after"),
the recording length from the saved file; what SafeStep was saying comes from the demo log (SAY lines, real
start times). Utterance lengths are re-rendered offline with the same voices (Piper for buddy speech, espeak-ng
for warnings) - no sound is played. Chunks overlapping SafeStep speech (+ tail) are replaced by silence, exactly
as buddy.EchoMask does live, and Vosk is run on the original and on the masked audio.
usage: echo_replay.py DEMO_LOG BUDDY_LOG [BUDDY_LOG ...] [--utterances DIR] [--tail 0.6]"""
import argparse
import datetime as dt
import glob
import io
import json
import os
import re
import subprocess
import wave

import numpy as np
import vosk

ap = argparse.ArgumentParser()
ap.add_argument("demo_log")
ap.add_argument("buddy_logs", nargs="+")
ap.add_argument("--utterances", default=os.path.expanduser("~/safestep/dev_v74/buddy/utterances"))
ap.add_argument("--vosk-model", default=os.path.expanduser("~/safestep/dev_v74/buddy/models/vosk-model-small-en-in-0.4"))
ap.add_argument("--piper-voice", default=os.path.expanduser("~/safestep/dev_v74/buddy/voices/en_US-lessac-medium.onnx"))
ap.add_argument("--tail", type=float, default=0.6)
ap.add_argument("--day", default="2026-11-13")
a = ap.parse_args()


def t_of(hms):
    return dt.datetime.strptime(f"{a.day} {hms}", "%Y-%m-%d %H:%M:%S.%f").timestamp()


SAY = re.compile(r'^(\d\d:\d\d:\d\d\.\d+) SAY "(.*)" \(priority (\d)')
says = [(t_of(m.group(1)), m.group(2), int(m.group(3))) for l in open(a.demo_log)
        for m in [SAY.match(l.rstrip("\n"))] if m]
CUE = re.compile(r"^(\d\d:\d\d:\d\d\.\d+) cue ([\d.]+) s -> microphone opens after ([\d.]+) s")
HEARD = re.compile(r"^(\d\d:\d\d:\d\d\.\d+) heard ")
opens, heards = [], []
for bl in a.buddy_logs:
    for l in open(bl):
        m = CUE.match(l)
        if m:
            opens.append(t_of(m.group(1)) + float(m.group(3)))
        m = HEARD.match(l)
        if m:
            heards.append(t_of(m.group(1)))

from piper import PiperVoice   # noqa: E402
pv = PiperVoice.load(a.piper_voice)
_dur = {}


def duration(text, prio):
    if (text, prio) in _dur:
        return _dur[(text, prio)]
    if text.startswith("Buddy,"):
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            pv.synthesize_wav(text, wf)
        buf.seek(0)
        with wave.open(buf) as w:
            d = w.getnframes() / w.getframerate()
    else:   # warnings (espeak via speech-dispatcher; no espeak-ng CLI on the Jetson): "Obstacle ahead" measured
        # 1.3 s on the WILLEN monitor (its protection time); others ~0.085 s per character (same voice)
        d = 1.3 if text == "Obstacle ahead" else 0.085 * len(text)
    _dur[(text, prio)] = d
    return d


vosk.SetLogLevel(-1)
vm = vosk.Model(a.vosk_model)


def recognise(pcm):
    r = vosk.KaldiRecognizer(vm, 16000)
    for i in range(0, len(pcm), 3200):
        r.AcceptWaveform(pcm[i:i + 3200])
    return json.loads(r.FinalResult()).get("text", "")


rows = []
for f in sorted(glob.glob(os.path.join(a.utterances, "*.wav"))):
    stem = os.path.basename(f)[:-4]
    saved = dt.datetime.strptime(stem, "%Y%m%d-%H%M%S").timestamp()
    with wave.open(f) as w:
        pcm = w.readframes(w.getnframes())
    secs = len(pcm) / 32000
    # the 'heard' line is written just before saving: the matching one is within 1 s before the file's stamp+1
    hs = [h for h in heards if saved - 0.2 <= h < saved + 1.0]
    if not hs:
        continue
    t_end = hs[0]
    op = [o for o in opens if t_end - secs - 1.5 <= o <= t_end - secs + 1.0]
    t_open = op[-1] if op else t_end - secs
    x = np.frombuffer(pcm, np.int16).copy()
    masked_s, overlaps = 0.0, []
    for ts_, text, prio in says:
        d = duration(text, prio)
        s0, s1 = ts_ - t_open, ts_ + d + a.tail - t_open
        if ts_ + d <= t_open:          # ended before the mic opened: no tail (same rule as buddy.EchoMask)
            continue
        if s1 <= 0 or s0 >= secs:
            continue
        overlaps.append(f"{text[:40]!r} ({max(0, s0):.1f}-{min(secs, s1):.1f} s)")
        c0, c1 = int(max(0, s0) * 10), int(np.ceil(min(secs, s1) * 10))   # whole 100 ms chunks, as live
        x[c0 * 1600:c1 * 1600] = 0
        masked_s += (c1 - c0) * 0.1
    before = recognise(pcm)
    after = recognise(x.tobytes()) if masked_s else before
    rows.append((stem, secs, before, after, masked_s, overlaps))
    print(f"\n{stem} ({secs:.1f} s, mic open {dt.datetime.fromtimestamp(t_open).strftime('%H:%M:%S.%f')[:-3]})")
    print(f"   SafeStep speaking during the recording: {'; '.join(overlaps) or 'nothing'}")
    print(f"   heard WITHOUT mask: {before!r}")
    if masked_s:
        print(f"   heard WITH mask:    {after!r}   (masked {masked_s:.1f} s)")
print(f"\n{len(rows)} recordings; {sum(1 for r in rows if r[4])} overlapped SafeStep speech; "
      f"transcript changed by the mask in {sum(1 for r in rows if r[4] and r[2] != r[3])}")
