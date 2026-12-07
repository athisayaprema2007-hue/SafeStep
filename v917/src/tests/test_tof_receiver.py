#!/usr/bin/env python3
"""v7.4 DEV forward-ToF receiver check with a SIMULATED Pico on a pseudo-terminal (no hardware)."""
import _buildroot  # noqa: F401  v9.3 R4: provenance in this test's log
import json
import os
import pty
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tof"))
import tof_receiver as T       # noqa: E402

fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{info}]"))
    fails += 0 if cond else 1


def line(payload):
    return f"{payload}*{T.xorsum(payload):02X}\n".encode()


master, slave = pty.openpty()
port = os.ttyname(slave)
out = os.path.join(tempfile.mkdtemp(), "tof.json")
t0_us = 5_000_000
stop = threading.Event()


def fake_pico():
    os.write(master, b"#SSTOF,boot,proto=1,res=64,hz=15\n")
    seq, t_start, buf = 0, time.monotonic(), b""
    os.set_blocking(master, False)
    while not stop.is_set():
        now_us = t0_us + int((time.monotonic() - t_start) * 1e6)
        try:
            buf += os.read(master, 256)
        except (BlockingIOError, OSError):
            pass
        while b"\n" in buf:
            ln, buf = buf.split(b"\n", 1)
            if ln.startswith(b"P,"):
                os.write(master, line(f"Q,{ln[2:].decode()},{now_us}"))
        seq += 1
        zones = []
        for i in range(64):
            if i < 40:
                zones.append(f"{500 + i}:5:1")          # valid
            elif i < 48:
                zones.append(f"{900 + i}:9:1")          # valid (merged)
            elif i < 56:
                zones.append("0:255:0")                 # no target -> unknown
            else:
                zones.append(f"{1200 + i}:4:1")         # phase fail -> unknown, keeps code 4
        os.write(master, line(f"F,{seq},{now_us},{now_us + 12000},64," + ",".join(zones)))
        if seq == 3:
            os.write(master, b"F,999,1,2,64,1:5:1*00\n")  # corrupt checksum
        if seq % 15 == 0:
            os.write(master, line(f"H,{seq},{now_us}"))
        time.sleep(1 / 15)


th = threading.Thread(target=fake_pico, daemon=True)
th.start()
st = T.run(port, out, once_s=3.5)
stop.set()
fr = st.get("frame") or {}
z = fr.get("zones") or []
check("1 frames received and connected", st.get("connected") and fr.get("seq", 0) > 20, (st.get("connected"), fr.get("seq")))
check("2 status 5 and 9 with a target -> mm kept",
      len(z) == 64 and z[0]["mm"] == 500 and z[40]["mm"] == 940 and z[40]["status"] == 9)
check("3 no target (255/0) -> UNKNOWN (mm null), code kept", z[50]["mm"] is None and z[50]["status"] == 255)
check("4 phase fail (4) -> UNKNOWN even with a distance value, code kept", z[60]["mm"] is None and z[60]["status"] == 4)
check(f"5 valid zone count {fr.get('valid_zones')} == 48", fr.get("valid_zones") == 48)
check("6 corrupt line rejected and counted", st.get("bad_lines", 0) >= 1, st.get("bad_lines"))
check(f"7 clock mapped with uncertainty {fr.get('clock_unc_ms')} ms reported",
      fr.get("t_ready_mono") is not None and fr.get("clock_unc_ms") is not None and fr["clock_unc_ms"] < 50)
check("8 Pico read time reported (12 ms simulated)", abs(fr.get("read_ms", 0) - 12.0) < 0.01)
check("9 state file written", json.load(open(out)).get("frame", {}).get("seq") == fr.get("seq"))
check("10 zone orientation helper: zone 0 = scene top-right, zone 63 = bottom-left",
      T.zone_scene_rc(0) == (0, 7) and T.zone_scene_rc(63) == (7, 0))
st2 = T.run("/dev/null-no-such-port", out, once_s=1.5)
check("11 no device -> connected false, no frame (unknown, not clear)", not st2["connected"] and st2["frame"] is None)
print("\nNOTE: simulated Pico on a pseudo-terminal; real hardware not tested.")
print("ALL PASSED" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
