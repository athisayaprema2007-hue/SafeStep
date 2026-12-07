#!/usr/bin/env python3
"""Offline checks for failure detection (HealthMonitor) on synthetic frames and on recorded frames."""
import os  # noqa: F811
import _buildroot  # v9.2 F7: the build under test
import glob, os, sys
import numpy as np, cv2
sys.path.insert(0, _buildroot.ROOT)
import detect_demo as d

fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + (f"   [{info}]" if info else ""))
    fails += 0 if cond else 1


rng = np.random.default_rng(0)
rec = sorted(glob.glob("/home/athisayacherub/safestep/recordings/*/"))[0]
names = [l.split()[0] for l in open(rec + "frames.txt") if not l.startswith("#")]
real = [cv2.imread(rec + n) for n in names[2000:2060]]        # 4 s of real footage


def run(frames, fps=15.0, fps_val=15.0):
    hm = d.HealthMonitor()
    ev = []
    for i, f in enumerate(frames):
        for e in hm.update(f, 100 + i / fps, fps_val):
            ev.append((round(i / fps, 2), e[0], e[1]))
    return ev


def noisy(f):
    return np.clip(f.astype(np.int16) + rng.integers(-3, 4, f.shape), 0, 255).astype(np.uint8)


ev = run(real)
check("real footage (4 s): no health alarms", ev == [], ev)

black = [noisy(np.full((720, 1280, 3), 8, np.uint8)) for _ in range(45)]
ev = run(real[:15] + black + real[15:45])
check("lens covered (dark) 3 s: 'blocked' announced", any(e[1:] == ("problem", "blocked") for e in ev), ev)
t_b = next((e[0] for e in ev if e[1:] == ("problem", "blocked")), None)
check(f"  ... announced {t_b - 1.0 if t_b else 0:.2f} s after covering (hold 1.5 s)", t_b is not None and t_b - 1.0 <= 1.6)
check("  ... 'recovered' after uncovering", any(e[1:] == ("recovered", "blocked") for e in ev), ev)

frozen = [real[10].copy() for _ in range(45)]
ev = run(real[:10] + frozen + real[10:40])
check("frozen image 3 s: 'frozen' announced", any(e[1:] == ("problem", "frozen") for e in ev), ev)

still = [noisy(real[10]) for _ in range(60)]   # still camera, normal sensor noise
ev = run(still)
check("still camera with sensor noise: NOT reported frozen", not any(e[2] == "frozen" for e in ev), ev)

white = [noisy(np.full((720, 1280, 3), 250, np.uint8)) for _ in range(45)]
ev = run(white)
check("pointed into bright light: 'glare' announced", any(e[1:] == ("problem", "glare") for e in ev), ev)

hm = d.HealthMonitor()
ev = []
for i in range(5):
    ev += hm.update(None, 200 + i * 1.0, 0)
check("camera disconnected: 'lost' announced within 2 s", any(e[1] == "lost" and e[0] == "problem" for e in ev), ev)
check("  ... not repeated every second (repeat interval 20 s)", sum(e[1] == "lost" for e in ev) == 1, ev)

ev = run(real * 2, fps_val=5.0)
check("slow (5 fps for > 3 s): 'slow' announced", any(e[1:] == ("problem", "slow") for e in ev), ev)

print(f"\n{'ALL PASSED' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)

