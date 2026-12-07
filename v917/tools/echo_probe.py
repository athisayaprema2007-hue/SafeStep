#!/usr/bin/env python3
"""How long does the loudspeaker's sound reach the microphone compared with SafeStep's 'now speaking' flag?
Listens for N seconds (memory only, nothing saved), prints loudness per 100 ms next to the flag. Run it, and within
2 s have SafeStep say something. usage: echo_probe.py [seconds]"""
import json
import subprocess
import sys
import time

import numpy as np

SEC = float(sys.argv[1]) if len(sys.argv) > 1 else 9
src = subprocess.run("pactl list short sources | grep -m1 Webcam | cut -f2", shell=True, capture_output=True,
                     text=True).stdout.strip()
p = subprocess.Popen(["parec", "--format=s16le", "--rate=16000", "--channels=1", "--latency-msec=50",
                      "--device=" + src], stdout=subprocess.PIPE)
rows, t0 = [], time.monotonic()
while time.monotonic() - t0 < SEC:
    b = p.stdout.read(3200)
    try:
        sp = json.load(open("/dev/shm/safestep_speaking.json"))
    except (OSError, ValueError):
        sp = {}
    a = np.frombuffer(b, np.int16).astype(np.float32)
    rows.append((time.monotonic() - t0, bool(sp.get("speaking")), int(np.sqrt(np.mean(a ** 2)))))
p.terminate()
quiet = sorted(r[2] for r in rows)[len(rows) // 5]
print("background level about", quiet)
on = [r[0] for r in rows if r[1]]
loud = [r[0] for r in rows if r[2] > max(3 * quiet, quiet + 150)]
if on and loud:
    print(f"flag 'speaking': {on[0]:.1f} s to {on[-1]:.1f} s; loudspeaker heard by the microphone: {loud[0]:.1f} s to "
          f"{loud[-1]:.1f} s")
    print(f"sound starts {loud[0] - on[0]:+.2f} s after the flag; sound ENDS {loud[-1] - on[-1]:+.2f} s after the flag "
          f"ends; loudest {max(r[2] for r in rows)}")
print(" ".join(f"{'S' if r[1] else '.'}{r[2]}" for r in rows))
