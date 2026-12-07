#!/usr/bin/env python3
"""Offline checks: naming never delays the warning; unstable or unsure labels -> 'Obstacle ahead'."""
import os  # noqa: F811
import _buildroot  # v9.2 F7: the build under test
import sys
sys.path.insert(0, _buildroot.ROOT)
import detect_demo as d

W, H = 1280, 720
cor = d.Corridor("0.30,0.70,0.42,0.58,0.45", W, H)
DOOR = (450, 150, 820, 700)
PERSON, CHAIR, TV, FRIDGE, BACKPACK = 0, 56, 62, 72, 24
fails = 0


def check(name, cond):
    global fails
    print(("PASS " if cond else "FAIL ") + name)
    fails += 0 if cond else 1


def run(label_seq, conf_seq, box=DOOR, t0=100.0):
    """Feed one box per frame with the given labels; return (alert frame index, alert track, n tracks)."""
    flt = d.ObstacleFilter(cor)
    for i, (c, cf) in enumerate(zip(label_seq, conf_seq)):
        a = flt.update([(*box, c, cf)], t0 + i * 0.1)
        if a:
            return i, a, len({t.id for t in flt.tracker.tracks})
    return None, None, len({t.id for t in flt.tracker.tracks})


N = 12
# 1. Warning timing: flickering label alerts on the SAME frame as a stable label.
i_stable, a_stable, _ = run([FRIDGE] * N, [0.55] * N)
i_flick, a_flick, ntracks = run([FRIDGE, TV] * (N // 2), [0.51, 0.45] * (N // 2))
check("stable label: alert after persistence", i_stable is not None)
check("flickering label: alert on the same frame (no delay from naming)",
      i_flick is not None and i_flick == i_stable)
check("flickering label: one physical track, not one per label", ntracks == 1)

# 2. Wording.
txt, why = d.spoken_text(a_flick.labels, a_flick.cls)
check("flickering door -> 'Obstacle ahead'", txt == "Obstacle ahead")
check("  ... reason says label unstable", why.startswith("label unstable"))
txt, _ = d.spoken_text(a_stable.labels, a_stable.cls)
check("stable but unsure 'refrigerator' (0.55) -> 'Obstacle ahead'", txt == "Obstacle ahead")

_, a, _ = run([PERSON] * N, [0.85] * N, box=(500, 100, 800, 710))
check("stable confident person -> named", d.spoken_text(a.labels, a.cls)[0] == "Possible obstacle: person")

_, a, _ = run([CHAIR] * N, [0.50] * N, box=(520, 380, 760, 700))
check("stable chair at 0.50 -> generic with default 0.6", d.spoken_text(a.labels, a.cls)[0] == "Obstacle ahead")
check("  ... named with a per-class chair threshold of 0.45",
      d.spoken_text(a.labels, a.cls, per_class={"chair": 0.45})[0] == "Possible obstacle: chair")

# 3. Mostly-stable label (1 flicker in 12) still counts as agreement >= 70 %.
seq = [BACKPACK] * N
seq[5] = 26  # handbag once
_, a, _ = run(seq, [0.8] * N, box=(560, 420, 740, 700))
check("backpack with one 'handbag' flicker -> named backpack", d.spoken_text(a.labels, a.cls)[0] == "Possible obstacle: backpack")

# 4. Label flicker does not cause a second announcement of the same object.
flt = d.ObstacleFilter(cor)
alerts = 0
for i in range(60):
    c = [FRIDGE, TV, FRIDGE, FRIDGE, TV][i % 5]
    alerts += bool(flt.update([(*DOOR, c, 0.5)], 500 + i * 0.1))
check("door flickering for 6 s: announced once", alerts == 1)

# 5. Two different objects side by side with different labels stay separate tracks.
flt = d.ObstacleFilter(cor)
for i in range(10):
    flt.update([(400, 300, 600, 700, CHAIR, 0.8), (650, 300, 850, 700, PERSON, 0.9)], 600 + i * 0.1)
check("chair and person side by side: two tracks", len(flt.tracker.tracks) == 2)

# 6. Too little label evidence at alert time -> generic wording; warning itself is not delayed.
_, a, _ = run([PERSON] * N, [0.9] * N, box=(500, 100, 800, 710))
check("confident person but only %d frames < min_frames 10 -> 'Obstacle ahead'" % len(a.labels),
      d.spoken_text(a.labels, a.cls, min_frames=10)[0] == "Obstacle ahead")
i_min, _, _ = run([PERSON] * N, [0.9] * N, box=(500, 100, 800, 710))
check("  ... alert still on the same frame as without min_frames", i_min == i_stable)

# 7. Tuned config: a backpack labelled 'cat' at 0.79 is not named; real backpack at 0.58 is.
import json
cfg = json.load(open("/home/athisayacherub/safestep/config/label_naming.json"))
pc = {k: v for k, v in cfg["per_class"].items() if not k.startswith("_")}
cat_hist = [(15, 0.79)] * 12
bag_hist = [(BACKPACK, 0.58)] * 12
check("config: 'cat' at 0.79 -> 'Obstacle ahead'", d.spoken_text(cat_hist, 15, 0.6, 0.7, pc, 10)[0] == "Obstacle ahead")
check("config: backpack at 0.58 -> named", d.spoken_text(bag_hist, BACKPACK, 0.6, 0.7, pc, 10)[0] == "Possible obstacle: backpack")
check("config: person has no per-class value (no data yet)", "person" not in pc)

print(f"\n{'ALL PASSED' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)

