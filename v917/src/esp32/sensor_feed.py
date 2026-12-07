#!/usr/bin/env python3
"""SafeStep timestamped sensor feed (Jetson side). READ-ONLY: nothing is ever written to the ESP32.

Reads the ESP32 (firmware "SafeStep BT 1.0.0", protocol v1) over USB serial, validates every
line, stamps it with the Jetson's clocks, and
  1. appends one JSON record per line to   ~/safestep/esp32/feed/feed_<stamp>.jsonl
  2. keeps the latest merged state in      /dev/shm/safestep_sensors.json  (atomic replace)
so the detection program (or anything else) can read fresh sensor values later.

Line types understood (see docs/ESP32_SENSORS.md):
  SS,v=1,t=T,...*XX   telemetry, XOR checksum verified       (every 0.2-1.0 s)
  SS,v=1,t=H,...*XX   heartbeat                               (when idle, 5 s)
  SS,v=1,t=B,...*XX   boot record
  S1: d S2: d ...     human-readable status, strict regex     (every 0.5 s, no checksum)
Anything else is either a known boot/info text line or counted as "bad" and skipped.

A distance of -1 means UNKNOWN (no valid reading). It never means "clear".
The ESP32's own buzzer alerts are untouched; this program only listens.

Usage:
  python3 sensor_feed.py                     # live, runs until Ctrl+C
  python3 sensor_feed.py --duration 60       # live for 60 s
  python3 sensor_feed.py --replay capture_X.log   # offline test on a recorded capture
"""
import argparse, glob, json, os, re, signal, sys, time

FEED_VERSION = "1"
SENSOR_LABELS = {  # PROVISIONAL, from the 2026-11-08 finger test on the unworn unit
    1: "right", 2: "left", 3: "front", 4: "back"}
HEALTH_LONG = {"INVALID": "INV", "READ_ERROR": "ERR", "MUX_ERROR": "MUX", "INIT_FAIL": "NOI", "OK": "OK"}

SS_RE = re.compile(r"^(SS,[^*]*)\*([0-9A-Fa-f]{2})$")
STATUS_RE = re.compile(
    r"^S1: (-?\d+) S2: (-?\d+) S3: (-?\d+) S4: (-?\d+) ACC: ([\d.]+) WATER: (\d+) \| "
    r"Obs: ([01]) Mot: ([01]) Wat: ([01]) \| Alert: ([A-Z_ ]+?) \| ToF usable: (\d)/4 \| "
    r"Health: S1=([A-Z_]+)\(rs=(\d+)\) S2=([A-Z_]+)\(rs=(\d+)\) S3=([A-Z_]+)\(rs=(\d+)\) "
    r"S4=([A-Z_]+)\(rs=(\d+)\) \| Distance: (\w+) \|.*Scan ms: (\d+)$")
INFO_PREFIXES = ("SafeStep BT starting", "MPU ", "S1 INIT", "S2 INIT", "S3 INIT", "S4 INIT",
                 "Bluetooth", "Setup complete", "ToF:", "Ultrasonic:", "Protocol v", "Phone ",
                 "rst:", "configsip", "clk_drv", "mode:", "load:", "entry ", "ho ", "ets ")


def checksum(payload):
    acc = 0
    for ch in payload.encode("ascii", "replace"):
        acc ^= ch
    return acc


def parse_line(text):
    """Return (kind, fields) for one raw line. kind in T/H/B/status/info/bad/blank."""
    text = text.strip()
    if not text:
        return "blank", {}
    m = SS_RE.match(text)
    if m:
        payload, crc = m.group(1), int(m.group(2), 16)
        if checksum(payload) != crc:
            return "bad", {"why": "checksum", "raw": text[:160]}
        kv = {}
        for part in payload.split(",")[1:]:
            if "=" not in part:
                return "bad", {"why": "field", "raw": text[:160]}
            k, v = part.split("=", 1)
            kv[k] = v
        t = kv.get("t")
        if kv.get("v") != "1" or t not in ("T", "H", "B"):
            return "bad", {"why": "version/type", "raw": text[:160]}
        try:
            f = {"seq": int(kv["seq"]), "esp_up_ms": int(kv["up"])}
            if t == "T":
                f["d"] = [int(kv[f"d{i}"]) for i in range(1, 5)]
                f["h"] = [kv[f"h{i}"] for i in range(1, 5)]
                f.update(valid=int(kv["dv"]), dmin=int(kv["dmin"]), water=int(kv["w"]),
                         water_raw=int(kv["wr"]), motion=int(kv["mo"]), alert=kv["a"])
            elif t == "H":
                f["alert"] = kv["a"]
            else:
                f.update(fw=kv.get("fw"), dev=kv.get("dev"))
        except (KeyError, ValueError):
            return "bad", {"why": "value", "raw": text[:160]}
        return t, f
    m = STATUS_RE.match(text)
    if m:
        g = m.groups()
        return "status", {
            "d": [int(x) for x in g[0:4]], "acc": float(g[4]), "water_raw": int(g[5]),
            "obstacle": int(g[6]), "motion": int(g[7]), "water": int(g[8]), "alert": g[9],
            "valid": int(g[10]),
            "h": [HEALTH_LONG.get(g[11 + 2 * i], g[11 + 2 * i]) for i in range(4)],
            "rs": [int(g[12 + 2 * i]) for i in range(4)],
            "distance": g[19], "scan_ms": int(g[20])}
    if text.startswith(INFO_PREFIXES):
        return "info", {"text": text[:160]}
    return "bad", {"why": "unrecognised", "raw": text[:160]}


class Feed:
    def __init__(self, log_path, state_path):
        self.log = open(log_path, "a", buffering=1) if log_path else None
        self.state_path = state_path
        self.counts = {k: 0 for k in ("T", "H", "B", "status", "info", "bad", "blank", "connect_noise")}
        self.synced = False   # becomes True at the first valid line after each (re)connect
        self.bad_why = {}
        self.seq_gaps = 0
        self.esp_restarts = 0
        self.last_seq = None
        self.last_up = None
        self.offset_min = None   # min(host_mono - esp_up): best-case link delay reference
        self.state = {
            "feed_version": FEED_VERSION, "connected": False, "port": None,
            "sensors": {str(i): {"label": SENSOR_LABELS[i], "label_status": "provisional",
                                 "mm": -1, "health": "NOI", "mono": None, "src": None}
                        for i in range(1, 5)},
            "water": None, "water_raw": None, "motion": None, "acc": None, "alert": None,
            "esp": {"fw": None, "seq": None, "up_ms": None, "restarts": 0},
            "last_line_mono": None, "last_telemetry_mono": None, "updated": None}

    def record(self, mono, wall, kind, fields):
        if kind in ("T", "H", "B", "status"):
            self.synced = True
        elif kind in ("bad", "info") and not self.synced:
            # Bytes emitted while the ESP32 resets/boots after we connect: expected, not an error.
            kind, fields = "connect_noise", {"raw": fields.get("raw", fields.get("text", ""))[:80]}
        self.counts[kind] = self.counts.get(kind, 0) + 1
        if kind == "blank":
            return
        if kind == "bad":
            self.bad_why[fields["why"]] = self.bad_why.get(fields["why"], 0) + 1
        rec = {"mono": round(mono, 3), "wall": wall, "kind": kind}
        rec.update(fields)
        st = self.state
        if kind in ("T", "H", "B", "status"):
            # Only VALID data counts as "the ESP32 is alive"; garbled bytes during a glitchy reconnect
            # must not make a dead link look fresh (found 2026-11-12).
            st["last_line_mono"] = rec["mono"]
        if kind in ("T", "H", "B"):
            seq, up = fields["seq"], fields["esp_up_ms"]
            restarted = kind == "B" or (self.last_up is not None and up < self.last_up)
            if restarted:
                self.esp_restarts += 1
                st["esp"]["restarts"] = self.esp_restarts
                rec["esp_restart"] = True
                self.offset_min = None
            elif self.last_seq is not None and seq != self.last_seq + 1:
                self.seq_gaps += 1
                rec["seq_gap"] = seq - self.last_seq - 1
            self.last_seq, self.last_up = seq, up
            off = mono - up / 1000.0
            self.offset_min = off if self.offset_min is None else min(self.offset_min, off)
            rec["link_delay_ms"] = round((off - self.offset_min) * 1000, 1)  # relative, >= 0
            st["esp"].update(seq=seq, up_ms=up)
            if kind == "B":
                st["esp"]["fw"] = fields.get("fw")
        if kind in ("T", "status"):
            for i in range(4):
                s = st["sensors"][str(i + 1)]
                s.update(mm=fields["d"][i], health=fields["h"][i], mono=rec["mono"], src=kind)
            st.update(water=fields["water"], water_raw=fields["water_raw"],
                      motion=fields["motion"], alert=fields["alert"])
            if kind == "status":
                st["acc"] = fields["acc"]
            else:
                st["last_telemetry_mono"] = rec["mono"]
        if kind == "H":
            st["alert"] = fields["alert"]
        if self.log:
            self.log.write(json.dumps(rec, separators=(",", ":")) + "\n")
        if kind in ("T", "H", "B", "status"):
            self.write_state()

    def write_state(self):
        if not self.state_path:
            return
        self.state["updated"] = round(time.monotonic(), 3)
        tmp = self.state_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.state, f, separators=(",", ":"))
        os.replace(tmp, self.state_path)

    def set_link(self, connected, port=None):
        if connected:
            self.synced = False
        self.state["connected"] = connected
        self.state["port"] = port
        self.write_state()
        if self.log:
            self.log.write(json.dumps({"mono": round(time.monotonic(), 3),
                                       "wall": wall_now(), "kind": "link",
                                       "connected": connected, "port": port}) + "\n")

    def summary(self):
        s = self.state["sensors"]
        d = " ".join(f"S{i}({s[str(i)]['label']})={s[str(i)]['mm']}" for i in range(1, 5))
        return (f"T={self.counts['T']} status={self.counts['status']} H={self.counts['H']} "
                f"bad={self.counts['bad']} {self.bad_why or ''} connect_noise={self.counts['connect_noise']} "
                f"gaps={self.seq_gaps} "
                f"restarts={self.esp_restarts} | {d} water={self.state['water']} "
                f"alert={self.state['alert']}")


def wall_now():
    t = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t)) + f".{int((t % 1) * 1000):03d}"


def find_port(globber=glob.glob):
    """v7.6 DEV: the ESP32's CP2102 by its stable USB id first, then /dev/ttyUSB* only. NEVER /dev/ttyACM*: that is
    where the forward-ToF Pico appears, and 'ttyACM0' sorts before 'ttyUSB0' - the old rule would have opened (and
    RTS-pulsed) the Pico's port whenever both were plugged in (audit 2026-11-13; no Pico attached yet)."""
    by_id = sorted(globber("/dev/serial/by-id/*CP210*") + globber("/dev/serial/by-id/*Silicon_Labs*"))
    if by_id:
        return by_id[0]
    ports = sorted(globber("/dev/ttyUSB*"))
    return ports[0] if ports else None


def run_replay(path, feed):
    """Offline test: feed lines from an esp32_capture.py log, using its recorded stamps."""
    for raw in open(path, "rb"):
        line = raw.decode("utf-8", "replace").rstrip("\n")
        if line.startswith("#") or " | " not in line:
            continue
        head, body = line.split(" | ", 1)
        parts = head.split()
        mono = float(parts[1])
        feed.record(mono, parts[0], *parse_line(body))


def pulse_reset(ser):
    """Normal run-mode reset via RTS (like the RESET button; DTR stays released, so never the bootloader).
    v7.5: a port that refuses the modem-control lines (seen as OSError) must not end the connection."""
    try:
        ser.dtr = False
        ser.rts = True
        time.sleep(0.15)
        ser.rts = False
    except (OSError, ValueError) as e:
        print(f"{wall_now()} reset pulse not possible on this port ({e.__class__.__name__})", flush=True)


def run_live(args, feed):
    import serial
    stop = {"now": False}
    signal.signal(signal.SIGINT, lambda *a: stop.update(now=True))
    signal.signal(signal.SIGTERM, lambda *a: stop.update(now=True))
    end = time.monotonic() + args.duration if args.duration > 0 else None
    next_print = time.monotonic() + args.print_every
    while not stop["now"] and (end is None or time.monotonic() < end):
        port = args.port or find_port()
        if not port:
            feed.set_link(False)
            time.sleep(1.0)
            continue
        try:
            ser = serial.Serial()
            ser.port, ser.baudrate, ser.timeout = port, 115200, 0.2
            ser.dtr = False     # never drive IO0 low: no bootloader, no upload
            ser.rts = False
            ser.open()
            if not args.no_reset:
                # Normal run-mode reset (same as the board's RESET button) so the stream starts clean.
                pulse_reset(ser)
            # Drop bytes buffered while nobody was reading (stale, repeated fragments seen at connect).
            ser.reset_input_buffer()
            feed.set_link(True, port)
            print(f"{wall_now()} connected {port} (ESP32 restarts once on connect)", flush=True)
            buf = b""
            last_good = time.monotonic()
            good_before = sum(feed.counts[k] for k in ("T", "H", "B", "status"))
            # v7.5 (2026-11-13 11:26: garbled data after power-on, 15 resets in 90 s): back off between resets
            # (6, 12, 24, 48, 96, 120 s) and stop resetting after --max-resets in a row; then only listen.
            resets, wait_s = 0, args.stuck_s
            while not stop["now"] and (end is None or time.monotonic() < end):
                chunk = ser.read(1024)
                now = time.monotonic()
                good = sum(feed.counts[k] for k in ("T", "H", "B", "status"))
                if good != good_before:
                    if resets:
                        print(f"{wall_now()} valid data again after {resets} reset(s)", flush=True)
                        feed.state.pop("problem", None)
                    good_before, last_good, resets, wait_s = good, now, 0, args.stuck_s
                elif not args.no_reset and now - last_good > wait_s and resets < args.max_resets:
                    # No valid line for a while: the ESP32 is stuck after a connect glitch
                    # (garbled output). Normal run-mode reset again, like pressing RESET.
                    resets += 1
                    print(f"{wall_now()} no valid data for {wait_s:.0f} s; resetting ESP32 (normal reset, no upload; "
                          f"{resets}/{args.max_resets})", flush=True)
                    pulse_reset(ser)
                    ser.reset_input_buffer()
                    buf, last_good = b"", time.monotonic()
                    feed.synced = False
                    wait_s = min(wait_s * 2, args.max_reset_wait)
                    feed.state["problem"] = f"no valid data; {resets} reset(s)"
                    feed.write_state()
                    if resets == args.max_resets:
                        print(f"{wall_now()} still no valid data: stopping resets, listening only. Check the cable "
                              f"and the ESP32 (its own buzzer does not depend on this link).", flush=True)
                        feed.state["problem"] = "no valid data; resets stopped"
                        feed.write_state()
                    continue
                if chunk:
                    buf += chunk
                    while b"\n" in buf:
                        raw, buf = buf.split(b"\n", 1)
                        text = raw.rstrip(b"\r").decode("utf-8", "replace")
                        feed.record(now, wall_now(), *parse_line(text))
                    if len(buf) > 4096:     # no newline in a long burst: garbage
                        feed.record(now, wall_now(), "bad", {"why": "overflow", "raw": ""})
                        buf = b""
                if now >= next_print:
                    print(f"{wall_now()} {feed.summary()}", flush=True)
                    next_print = now + args.print_every
            ser.close()
        except (OSError, serial.SerialException) as e:
            print(f"{wall_now()} serial error: {e}; waiting for the ESP32...", flush=True)
            feed.set_link(False)
            time.sleep(1.0)
    feed.set_link(False)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", help="serial device (default: the CP210x by-id link, else the first /dev/ttyUSB*; never /dev/ttyACM*, the Pico)")
    ap.add_argument("--duration", type=float, default=0, help="seconds to run (0 = until Ctrl+C)")
    ap.add_argument("--log-dir", default=os.path.expanduser("~/safestep/esp32/feed"))
    ap.add_argument("--state", default="/dev/shm/safestep_sensors.json")
    ap.add_argument("--no-reset", action="store_true", help="do not pulse RESET after opening")
    ap.add_argument("--print-every", type=float, default=5.0)
    ap.add_argument("--stuck-s", type=float, default=6.0, help="reset the ESP32 if no valid line for this long")
    ap.add_argument("--max-resets", type=int, default=6, help="v7.5: stop resetting after this many in a row")
    ap.add_argument("--max-reset-wait", type=float, default=120.0, help="v7.5: longest wait between resets (s)")
    ap.add_argument("--replay", help="offline: parse a capture_*.log instead of the serial port")
    args = ap.parse_args()

    os.makedirs(args.log_dir, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    if args.replay:
        feed = Feed(os.path.join(args.log_dir, f"replay_{stamp}.jsonl"), None)
        run_replay(args.replay, feed)
    else:
        feed = Feed(os.path.join(args.log_dir, f"feed_{stamp}.jsonl"), args.state)
        print(f"logging to {feed.log.name}; latest state in {args.state}", flush=True)
        run_live(args, feed)
    print("SUMMARY " + feed.summary(), flush=True)
    print(f"LOG={feed.log.name}")


if __name__ == "__main__":
    main()

