#!/usr/bin/env python3
"""Summarise live_bench.sh output: frame rate, read-to-decision latency, depth timing/age, memory, GPU, power, temps."""
import os, re, statistics as st, sys
O = os.path.expanduser("~/safestep/logs/v77_bench")
def med(v): return st.median(v) if v else float("nan")
def p95(v): return sorted(v)[int(0.95 * (len(v) - 1))] if v else float("nan")
for run in ("A_depth", "B_nodepth"):
    demo = open(f"{O}/{run}_demo.log", errors="replace").read().splitlines()
    fps, r2d, loop, dms, dage, swap = [], [], [], [], [], []
    for l in demo:
        if " fps=" not in l: continue
        m = re.search(r" fps=([\d.]+)", l); fps.append(float(m.group(1)))
        for key, arr in (("read2decision", r2d), ("loop", loop)):
            m = re.search(rf"{key}=([\d.]+)", l)
            if m: arr.append(float(m.group(1)))
        m = re.search(r"depth_ms=([\d.]+)", l); m and dms.append(float(m.group(1)))
        m = re.search(r"depth_age_med=([-\d.]+)", l); m and float(m.group(1)) >= 0 and dage.append(float(m.group(1)))
    fps, r2d, loop = fps[10:], r2d[10:], loop[10:]                  # skip the warm-up lines
    ram, gpu, cpu, pw, tj = [], [], [], [], []
    for l in open(f"{O}/{run}_tegrastats.txt", errors="replace"):
        m = re.search(r"RAM (\d+)/(\d+)MB", l); m and ram.append(int(m.group(1)))
        m = re.search(r"GR3D_FREQ (\d+)%", l); m and gpu.append(int(m.group(1)))
        m = re.search(r"CPU \[([^\]]+)\]", l)
        if m:
            c = [int(x.split("%")[0]) for x in m.group(1).split(",") if "%" in x]; c and cpu.append(sum(c) / len(c))
        m = re.search(r"VDD_IN (\d+)mW", l); m and pw.append(int(m.group(1)))
        m = re.search(r"tj@([\d.]+)C", l); m and tj.append(float(m.group(1)))
    print(f"{run}: fps median {med(fps):.1f} (min {min(fps) if fps else 0:.1f}); read->decision (2 s medians) median "
          f"{med(r2d):.0f} ms, worst {max(r2d) if r2d else 0:.0f} ms; loop {med(loop):.0f} ms")
    if dms:
        print(f"   depth inference median {med(dms):.0f} ms; depth age when used: median of 2 s medians {med(dage):.2f} s, "
              f"worst {max(dage):.2f} s")
    print(f"   RAM used {min(ram)}-{max(ram)} MB of 7619; GPU busy median {med(gpu):.0f}% p95 {p95(gpu)}%; CPU avg "
          f"{med(cpu):.0f}%; VDD_IN median {med(pw)/1000:.1f} W max {max(pw)/1000:.1f} W; tj max {max(tj):.1f} C")
    last = [l for l in demo if " depth=" in l][-1:] 
    if last:
        m = re.search(r"depth=(\w+) done=(\d+) bad=(\d+) replaced=(\d+)", last[0]); print("   depth counters:", m.group(0) if m else "-")
