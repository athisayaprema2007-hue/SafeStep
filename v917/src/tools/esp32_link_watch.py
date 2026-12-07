#!/usr/bin/env python3
"""READ-ONLY ESP32 link watcher (v7.5). Never opens the serial port, changes nothing.
One timestamped line whenever something changes:
  device present/absent and its USB port, data fresh/stale (from the feed's state file), ESP32 restarts
  (uptime went back: a power dip or reset WITHOUT a USB disconnect), buzzer alert, Jetson over-current counters,
plus every kernel line about the hub / cp210x. Distinguishes "board restarted" from "USB data link lost".
usage: esp32_link_watch.py [--log ~/safestep/logs/esp32_link_watch.log]"""
import argparse
import glob
import json
import os
import subprocess
import threading
import time

ap = argparse.ArgumentParser()
ap.add_argument("--log", default=os.path.expanduser("~/safestep/logs/esp32_link_watch.log"))
ap.add_argument("--state", default="/dev/shm/safestep_sensors.json")
a = ap.parse_args()


def stamp():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def write(line):
    with open(a.log, "a") as f:
        f.write(f"{stamp()} {line}\n")


def kernel():
    p = subprocess.Popen(["journalctl", "-k", "-f", "-n", "0", "--no-pager"], stdout=subprocess.PIPE, text=True)
    for line in p.stdout:
        if ("usb 1-2." in line or "cp210x" in line or "ttyUSB" in line) and " EP " not in line:
            write("KERNEL " + line.strip())


threading.Thread(target=kernel, daemon=True).start()
oc_dir = next((os.path.dirname(n) for n in glob.glob("/sys/class/hwmon/*/name")
               if open(n).read().strip() == "soctherm_oc"), None)
prev, prev_restarts = None, None
write("watcher start")
while True:
    dev = "present" if glob.glob("/dev/ttyUSB*") else "absent"
    port = next((os.path.basename(p) for p in glob.glob("/sys/bus/usb/devices/1-2.*")
                 if os.path.exists(p + "/idVendor") and open(p + "/idVendor").read().strip() == "10c4"), "none")
    try:
        s = json.load(open(a.state))
        age = time.monotonic() - float(s.get("last_line_mono") or -1e9)
        data = "fresh" if age < 3 else "stale"
        restarts = s.get("esp", {}).get("restarts")
        alert = s.get("alert")
        problem = s.get("problem") or ""
    except (OSError, ValueError):
        data, restarts, alert, problem = "none", None, None, ""
    oc = ",".join(open(f"{oc_dir}/oc{i}_event_cnt").read().strip() for i in (1, 2, 3)) if oc_dir else "?"
    if prev_restarts is not None and restarts is not None and restarts > prev_restarts and dev == "present":
        write(f"ESP32 RESTARTED while still on USB (restarts {prev_restarts} -> {restarts}): power dip or reset")
    prev_restarts = restarts if restarts is not None else prev_restarts
    cur = f"device={dev} port={port} data={data} alert={alert} oc={oc}" + (f" problem={problem}" if problem else "")
    if cur != prev:
        write(cur)
        prev = cur
    time.sleep(1)
