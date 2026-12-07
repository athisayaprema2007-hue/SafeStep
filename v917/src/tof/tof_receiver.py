#!/usr/bin/env python3
"""SafeStep forward ToF receiver (Pico H + VL53L5CX over USB serial). NOT YET TESTED WITH HARDWARE
(v7.6 DEV: explicit sensor state, staleness-safe read_state(); only simulated data so far).

Reads the Pico sketch's lines (tof/pico_vl53l5cx), validates checksums, keeps every zone that is not a
confirmed measurement as UNKNOWN (mm = null) with ST's exact target_status, maps the Pico clock to the
Jetson's CLOCK_MONOTONIC with round-trip pings, and writes /dev/shm/safestep_tof.json (atomic replace).
Not used for warnings: display/logging/buddy status only, until bench-verified.

Valid zone = target_status in VALID_STATUS and nb_target_detected >= 1 (ST UM2884: status 5 and 9 are
fully valid; others are unknown here, not "far" and not "clear").

Timing honesty: t_ready_mono is when the Pico SAW data-ready (polled ~1 ms), mapped to the Jetson clock
(+- clock_unc_ms). The measurement window ended before that by an undocumented sensor processing time and
spans about one ranging period (66.7 ms at 15 Hz). Both still need a bench offset measurement.
"""
import argparse
import glob
import json
import os
import sys
import time

VALID_STATUS = (5, 9)
ZONES = 64


def xorsum(s):
    c = 0
    for ch in s.encode("ascii", "replace"):
        c ^= ch
    return c


def check_line(raw):
    """Returns payload if the *XX checksum matches, else None."""
    if "*" not in raw:
        return None
    payload, _, chk = raw.rpartition("*")
    try:
        return payload if int(chk[:2], 16) == xorsum(payload) else None
    except ValueError:
        return None


def parse_frame(payload):
    """'F,seq,t_ready,t_read,n,d:s:k,...' -> dict or None (any malformed part -> None)."""
    p = payload.split(",")
    if len(p) < 5 or p[0] != "F":
        return None
    try:
        seq, t_ready, t_read, n = int(p[1]), int(p[2]), int(p[3]), int(p[4])
        if n != ZONES or len(p) != 5 + n:
            return None
        zones = []
        for z in p[5:]:
            d, s, k = (int(v) for v in z.split(":"))
            valid = s in VALID_STATUS and k >= 1
            zones.append({"mm": d if valid else None, "status": s, "n": k})
    except ValueError:
        return None
    return {"seq": seq, "t_ready_us": t_ready, "t_read_us": t_read, "zones": zones}


def zone_scene_rc(i):
    """Zone index -> (row from top, column from left) as seen in the SCENE, per ST DS13754 sec 5.1 (lens flips
    both axes: zone 0 sees the top-right). Mounting rotation is NOT included: verify on the bench."""
    return i // 8, 7 - (i % 8)


class ClockMap:
    """Pico micros() -> Jetson monotonic seconds, from the ping with the smallest round trip (last 30)."""

    def __init__(self):
        self.samples = []
        self.pending = {}
        self.wraps, self.last_us = 0, None

    def unwrap(self, us):
        if self.last_us is not None and us < self.last_us - 2 ** 31:
            self.wraps += 1
        self.last_us = us
        return us + self.wraps * 2 ** 32

    def sent(self, pid, t):
        self.pending[pid] = t

    def reply(self, pid, pico_us, t_recv):
        t_send = self.pending.pop(pid, None)
        if t_send is None:
            return
        rtt = t_recv - t_send
        off = (t_send + t_recv) / 2 - self.unwrap(pico_us) * 1e-6
        self.samples = (self.samples + [(rtt, off)])[-30:]

    def best(self):
        if not self.samples:
            return None, None
        rtt, off = min(self.samples)
        return off, rtt / 2 * 1000.0

    def to_mono(self, pico_us):
        off, unc = self.best()
        return (None, None) if off is None else (self.unwrap(pico_us) * 1e-6 + off, unc)


def find_port():
    c = sorted(glob.glob("/dev/serial/by-id/*Raspberry_Pi*Pico*") + glob.glob("/dev/serial/by-id/*RP2040*"))
    return c[0] if c else None


def write_state(path, st):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f)
    os.replace(tmp, path)


FRAME_STALE_S = 1.0          # no frame for this long while heartbeats arrive -> sensor not delivering
ERROR_HOLD_S = 3.0           # an error line from the Pico keeps the sensor state "error" this long


def sensor_state(st, now):
    """v7.6 DEV: one honest word for consumers. A Pico heartbeat ('connected') does NOT mean the SENSOR works.
    'ok' = a frame arrived within FRAME_STALE_S; 'error' = the Pico reported an error recently and no frame since;
    'no_frames' = Pico alive but no frames; 'disconnected' = no Pico."""
    fr = st.get("frame")
    if fr and now - fr["rx_mono"] <= FRAME_STALE_S:
        return "ok"
    if not st.get("connected"):
        return "disconnected"
    if st.get("last_error_mono") is not None and now - st["last_error_mono"] <= ERROR_HOLD_S:
        return "error"
    return "no_frames"


def read_state(path="/dev/shm/safestep_tof.json", now=None, max_age=0.5):
    """v7.6 DEV consumer helper. Returns (frame or None, why). A frame older than max_age (by Jetson receive time)
    is NOT returned: stale distances must never be shown as current. Unknown zones keep mm=None."""
    now = time.monotonic() if now is None else now
    try:
        with open(path) as f:
            st = json.load(f)
    except (OSError, ValueError):
        return None, "no ToF state file (receiver not running)"
    fr = st.get("frame")
    if not fr:
        return None, f"no frame ({st.get('sensor', 'unknown')})"
    age = now - fr["rx_mono"]
    if age > max_age:
        return None, f"stale: last frame {age:.1f} s old ({st.get('sensor', 'unknown')})"
    return fr, "ok"


def run(port_arg, out, once_s=None):
    import serial
    clock = ClockMap()
    st = {"connected": False, "port": None, "t_mono": time.monotonic(), "frame": None, "bad_lines": 0,
          "errors": [], "valid_status": list(VALID_STATUS), "last_error_mono": None, "sensor": "disconnected",
          "note": "UNKNOWN zones have mm=null. Not used for warnings. Timing offset not yet bench-measured."}

    def put():                                        # v7.6 DEV: every write carries the one-word sensor state
        st["sensor"] = sensor_state(st, time.monotonic())
        write_state(out, st)

    t_start, pid, ser, last_ping = time.monotonic(), 0, None, -1e9
    while once_s is None or time.monotonic() - t_start < once_s:
        port = port_arg or find_port()
        if ser is None:
            if not port:
                st.update(connected=False, port=None, t_mono=time.monotonic())
                put()
                time.sleep(1.0)
                continue
            try:
                ser = serial.Serial(port, 115200, timeout=0.2)
                st.update(port=port)
                print(f"opened {port}", flush=True)
            except Exception as e:
                st.update(connected=False, t_mono=time.monotonic(), errors=(st["errors"] + [str(e)])[-5:])
                put()
                time.sleep(1.0)
                continue
        try:
            if time.monotonic() - last_ping >= 1.0:          # one clock ping per second
                pid += 1
                last_ping = time.monotonic()
                clock.pending = {k: v for k, v in clock.pending.items() if last_ping - v < 5.0}
                clock.sent(pid, last_ping)
                ser.write(f"P,{pid}\n".encode())
            raw = ser.readline().decode("ascii", "replace").strip()
        except Exception as e:
            print(f"serial lost: {e}", flush=True)
            ser = None
            st.update(connected=False, t_mono=time.monotonic(), frame=None)
            put()
            continue
        t_rx = time.monotonic()
        if not raw:
            if st["frame"] and t_rx - st["frame"]["rx_mono"] > 1.0:
                st.update(connected=False)
            st["t_mono"] = t_rx
            put()
            continue
        if raw.startswith("#SSTOF"):
            if ",error," in raw:
                st["errors"] = (st["errors"] + [raw])[-5:]
                st["last_error_mono"] = t_rx
                put()
            continue
        payload = check_line(raw)
        if payload is None:
            st["bad_lines"] += 1
            continue
        if payload.startswith("Q,"):
            _, rid, us = payload.split(",")
            clock.reply(int(rid), int(us), t_rx)
            continue
        if payload.startswith("H,"):
            st.update(connected=True, t_mono=t_rx)
            put()
            continue
        fr = parse_frame(payload)
        if fr is None:
            st["bad_lines"] += 1
            continue
        t_ready, unc = clock.to_mono(fr["t_ready_us"])
        fr.update(rx_mono=t_rx, t_ready_mono=t_ready, clock_unc_ms=unc,
                  read_ms=(fr["t_read_us"] - fr["t_ready_us"]) / 1000.0,
                  valid_zones=sum(z["mm"] is not None for z in fr["zones"]))
        st.update(connected=True, t_mono=t_rx, frame=fr)
        put()
    return st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=None, help="serial device (default: auto-detect the Pico by id)")
    ap.add_argument("--out", default="/dev/shm/safestep_tof.json")
    ap.add_argument("--duration", type=float, default=None)
    a = ap.parse_args()
    try:
        run(a.port, a.out, a.duration)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
