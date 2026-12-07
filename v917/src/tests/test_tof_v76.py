#!/usr/bin/env python3
"""v7.6 DEV forward-ToF checks. ALL DATA IS SIMULATED (no Pico, no VL53L5CX exists yet): this verifies the
software's logic only - parsing, validity, clocks, staleness, sensor state and the ASSUMED camera geometry.
It is NOT hardware verification."""
import _buildroot  # v9.2 F7: provenance + exit status
import json
import os
import pty
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tof"))
import tof_receiver as T       # noqa: E402
import tof_fusion as F         # noqa: E402

fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + "[SIMULATED] " + name + ("" if cond else f"   [{info}]"), flush=True)
    fails += 0 if cond else 1


def framepayload(seq, zones, t_ready=1000, t_read=1500):
    return f"F,{seq},{t_ready},{t_read},64," + ",".join(f"{d}:{s}:{k}" for d, s, k in zones)


# 1. parsing and checksums
z = [(1000, 5, 1)] * 64
p = framepayload(1, z)
good = f"{p}*{T.xorsum(p):02X}"
check("1a valid line: checksum accepted and 64 zones parsed",
      T.check_line(good) == p and len(T.parse_frame(p)["zones"]) == 64)
check("1b corrupted line rejected (checksum)", T.check_line(good.replace("1000", "1001", 1)) is None)
check("1c wrong zone count rejected", T.parse_frame(framepayload(1, z[:63]).replace(",64,", ",63,")) is None
      and T.parse_frame(framepayload(1, z[:63])) is None)
check("1d malformed zone rejected", T.parse_frame(p.replace("1000:5:1", "x:5:1", 1)) is None)

# 2. ST status handling: only status 5/9 with >= 1 target is a distance; everything else is UNKNOWN (None)
zz = [(800, 5, 1), (800, 9, 1), (800, 5, 0), (800, 4, 1), (800, 6, 1), (800, 255, 1), (0, 0, 0)] + [(900, 5, 1)] * 57
fr = T.parse_frame(framepayload(2, zz))
mm = [x["mm"] for x in fr["zones"][:7]]
check(f"2 status 5/9 valid, 5 with no target / 4 / 6 / 255 / 0 UNKNOWN: {mm}",
      mm == [800, 800, None, None, None, None, None], mm)

# 3. clock mapping
cm = T.ClockMap()
cm.sent(1, 100.000)
cm.reply(1, 4_000_000_000, 100.010)                 # rtt 10 ms
cm.sent(2, 101.000)
cm.reply(2, 4_001_000_000, 101.002)                 # rtt 2 ms: the better sample
off, unc = cm.best()
check(f"3a best clock sample = smallest round trip (+-{unc:.1f} ms)", abs(unc - 1.0) < 1e-6)
t_wrapped, _ = cm.to_mono(5_000_000)                 # micros() wrapped past 2^32 (about 71.6 min)
check(f"3b micros() wrap handled: {t_wrapped - 101.001:.3f} s after the last ping (want about "
      f"{(2 ** 32 + 5_000_000 - 4_001_000_000) / 1e6:.3f})",
      abs((t_wrapped - 101.001) - (2 ** 32 + 5_000_000 - 4_001_000_000) / 1e6) < 0.01)

# 4. one-word sensor state: a heartbeat alone is NOT a working sensor
now = 50.0
cases = {"ok": {"connected": True, "frame": {"rx_mono": 49.8}, "last_error_mono": None},
         "error": {"connected": True, "frame": None, "last_error_mono": 49.0},
         "no_frames": {"connected": True, "frame": {"rx_mono": 45.0}, "last_error_mono": None},
         "disconnected": {"connected": False, "frame": None, "last_error_mono": None}}
got = {k: T.sensor_state(v, now) for k, v in cases.items()}
check(f"4 sensor state: {got}", all(k == v for k, v in got.items()), got)

# 5. staleness-safe reader
d = tempfile.mkdtemp()
pth = os.path.join(d, "tof.json")
T.write_state(pth, {"frame": {"rx_mono": 10.0, "zones": []}, "sensor": "ok"})
f1, w1 = T.read_state(pth, now=10.3)
f2, w2 = T.read_state(pth, now=11.0)
f3, w3 = T.read_state(os.path.join(d, "missing.json"), now=1.0)
check(f"5 fresh frame returned; stale frame refused ({w2}); missing file reported ({w3})",
      f1 is not None and f2 is None and f3 is None and "stale" in w2, (w1, w2, w3))

# 6. end to end: the receiver against a SIMULATED Pico on a virtual serial port (frames, then error-only)
master, slave = pty.openpty()
port = os.ttyname(slave)
out = os.path.join(d, "live.json")
stop, mode = threading.Event(), {"m": "frames"}


def fake_pico():
    os.set_blocking(master, False)
    os.write(master, b"#SSTOF,boot,proto=1,res=64,hz=15\n")
    seq, t0, buf, last_hb = 0, time.monotonic(), b"", 0.0
    while not stop.is_set():
        now_us = 7_000_000 + int((time.monotonic() - t0) * 1e6)
        try:
            buf += os.read(master, 256)
        except BlockingIOError:
            pass
        while b"\n" in buf:
            cmd, buf = buf.split(b"\n", 1)
            if cmd.startswith(b"P,"):
                q = f"Q,{cmd[2:].decode()},{now_us}"
                os.write(master, f"{q}*{T.xorsum(q):02X}\n".encode())
        if time.monotonic() - last_hb >= 1.0:
            last_hb = time.monotonic()
            hb = f"H,{seq},{now_us}"
            os.write(master, f"{hb}*{T.xorsum(hb):02X}\n".encode())
        if mode["m"] == "frames":
            seq += 1
            zs = [(600 if i in (27, 28, 35, 36) else 1500, 5, 1) for i in range(64)]
            pl = framepayload(seq, zs, now_us, now_us + 3000)
            os.write(master, f"{pl}*{T.xorsum(pl):02X}\n".encode())
        else:
            os.write(master, b"#SSTOF,error,no sensor; readings UNKNOWN\n")
        time.sleep(0.0667)


th = threading.Thread(target=fake_pico, daemon=True)
th.start()
rx = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(HERE), "tof", "tof_receiver.py"),
                       "--port", port, "--out", out, "--duration", "9"], stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL)
time.sleep(3.5)
st1 = json.load(open(out))
mode["m"] = "error"
time.sleep(3.0)
st2 = json.load(open(out))
rx.wait(timeout=10)
stop.set()
fr = st1.get("frame") or {}
check(f"6a simulated frames: sensor '{st1.get('sensor')}', {fr.get('valid_zones')} valid zones, clock mapped "
      f"(+-{fr.get('clock_unc_ms')} ms)", st1.get("sensor") == "ok" and fr.get("valid_zones") == 64
      and fr.get("t_ready_mono") is not None, st1)
check(f"6b simulated Pico alive but sensor failing: state '{st2.get('sensor')}' (not 'ok'), error recorded",
      st2.get("sensor") == "error" and any("no sensor" in e for e in st2.get("errors", [])), st2.get("sensor"))

# 7. ASSUMED camera geometry (labelled unverified) and logging-only distance per box
W, H = 1280, 720
cx = sum(F.zone_center_px(i, W, H)[0] for i in (27, 28, 35, 36)) / 4
cy = sum(F.zone_center_px(i, W, H)[1] for i in (27, 28, 35, 36)) / 4
check(f"7a the 4 central zones straddle the image centre ({cx:.0f}, {cy:.0f})", abs(cx - 640) < 1 and abs(cy - 360) < 1)
xs = [F.zone_center_px(i, W, H)[0] for i in range(64)]
check(f"7b 45 deg ToF field inside the 70 deg camera field: zone centres x {min(xs):.0f}..{max(xs):.0f} px",
      0 < min(xs) and max(xs) < W)
sim = {"zones": [{"mm": (600 if i in (27, 28, 35, 36) else 1500), "status": 5, "n": 1} for i in range(64)]}
centre_box = (560, 280, 720, 440)
r1 = F.distance_for_box(sim, centre_box, W, H)
unk = {"zones": [{"mm": None, "status": 4, "n": 1} for _ in range(64)]}
r2 = F.distance_for_box(unk, centre_box, W, H)
r3 = F.distance_for_box(None, centre_box, W, H)
check(f"7c box at the centre: {F.describe(r1)}", r1["min_mm"] == 600 and not r1["verified"]
      and "unverified" in F.describe(r1), r1)
check(f"7d all zones unknown -> unknown, never 'clear': {F.describe(r2)}; no frame -> {F.describe(r3)}",
      r2["min_mm"] is None and r3["min_mm"] is None and "unknown" in F.describe(r2), (r2, r3))
frames = [{"t_ready_mono": 100.00}, {"t_ready_mono": 100.07}, {"t_ready_mono": None}]
check("7e time pairing: nearest frame within 100 ms, nothing if too old",
      F.pick_frame(frames, 100.06)["t_ready_mono"] == 100.07 and F.pick_frame(frames, 100.5) is None)
cal = dict(F.DEFAULT_CALIB, rot90=1)
check("7f a 90 deg mounting rotation changes the mapping (configurable, to be set from the bench)",
      F.zone_center_px(0, W, H) != F.zone_center_px(0, W, H, cal))

print("\nNOTE: ALL SIMULATED. No Pico or VL53L5CX was used; geometry is assumed. Not hardware verification.")
print("ALL PASSED" if not fails else f"{fails} FAILED")
_buildroot.finish(fails)
