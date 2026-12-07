#!/usr/bin/env python3
"""Latency run: 10 fixed questions put to the RUNNING Buddy as if heard (buddy_ctl ask), spoken on the loudspeaker.
Reads the TIMING lines Buddy logs and prints one table. usage: latency_bench.py BUILD slow|fast
(end-of-speech detection and recognition are measured separately by eos_probe.py: typed questions have none)"""
import glob
import json
import os
import subprocess
import sys
import time

B = os.path.realpath(sys.argv[1])
MODE = sys.argv[2]
QUESTIONS = ["introduce yourself", "what is the capital of japan", "how do i make a cup of tea",
             "what is in front of me", "what is the weather in chennai", "what about tomorrow",
             "i want to cook dinner tonight", "something with rice", "how long does that take",
             "why is the sky blue"]
log = os.path.join(sorted(glob.glob(os.path.expanduser("~/safestep/logs/v917_*")))[-1], "buddy.log")
ctl = ["python3", os.path.join(B, "buddy", "buddy_ctl.py")]


def lines_from(pos):
    with open(log, errors="replace") as f:
        f.seek(pos)
        return f.read().splitlines(), f.tell()


def speaking():
    try:
        return bool(json.load(open("/dev/shm/safestep_speaking.json")).get("speaking"))
    except (OSError, ValueError):
        return False


subprocess.run(ctl + ["micoff"], check=False)
subprocess.run(ctl + [MODE], check=False)
time.sleep(1.0)
rows = []
for q in QUESTIONS:
    pos = os.path.getsize(log)
    t0 = time.monotonic()
    subprocess.run(ctl + ["ask", q], check=False, stdout=subprocess.DEVNULL)
    tm, llm, quiet = None, None, None
    while time.monotonic() - t0 < 75:
        time.sleep(0.25)
        got, _ = lines_from(pos)
        for ln in got:
            if " TIMING_LLM " in ln:
                llm = json.loads(ln.split(" TIMING_LLM ", 1)[1])
            elif " TIMING " in ln:
                tm = json.loads(ln.split(" TIMING ", 1)[1])
        done = tm is not None and (tm.get("intent") != "chat" or llm is not None or tm.get("llm_total_ms") is not None)
        if done and not speaking():
            quiet = quiet or time.monotonic()
            if time.monotonic() - quiet > 1.5:
                break
        else:
            quiet = None
    tm = dict(tm or {}, **(llm or {}))
    tm["q"] = q
    tm["all_done_s"] = round(time.monotonic() - t0 - 1.5, 1)
    rows.append(tm)
    time.sleep(2.0)                                   # like a person: a short pause before the next question


def f(v):
    return "-" if v is None else f"{v / 1000:.1f}"


print(f"\nMODE {MODE}  (seconds; from the question being complete)")
print(f"{'question':32} {'intent':8} {'tool':>5} {'1st tok':>7} {'1st sent':>8} {'llm all':>7} {'voice':>5} "
      f"{'queue':>5} {'cue at':>6} {'ANSWER at':>9} {'FIRST AUDIO':>11}")
for r in rows:
    print(f"{r['q'][:32]:32} {str(r.get('intent'))[:8]:8} {f(r.get('tool_ms')):>5} {f(r.get('llm_first_token_ms')):>7} "
          f"{f(r.get('llm_first_sentence_ms')):>8} {f(r.get('llm_total_ms')):>7} {f(r.get('ans_tts_ms')):>5} "
          f"{f(r.get('ans_queue_ms')):>5} {f(r.get('cue_audio_ms')):>6} {f(r.get('ans_audio_ms')):>9} "
          f"{f(r.get('first_audio_ms')):>11}")
a = sorted(r["ans_audio_ms"] for r in rows if r.get("ans_audio_ms") is not None)
fa = sorted(r["first_audio_ms"] for r in rows if r.get("first_audio_ms") is not None)
if a:
    print(f"answer starts: median {a[len(a) // 2] / 1000:.1f} s, mean {sum(a) / len(a) / 1000:.1f} s, max {a[-1] / 1000:.1f} s "
          f"({len(a)} of {len(rows)} measured)")
if fa:
    print(f"first audio:   median {fa[len(fa) // 2] / 1000:.1f} s, mean {sum(fa) / len(fa) / 1000:.1f} s, max {fa[-1] / 1000:.1f} s")
subprocess.run(ctl + ["micon"], check=False)
subprocess.run(ctl + ["sleep"], check=False)
print("JSON " + json.dumps(rows))
