#!/usr/bin/env python3
"""[SIMULATED] serial-port selection: the ESP32 feed and the Pico ToF receiver must never take each other's port.
Device lists are FAKE (no Pico has ever been attached). Real ESP32 names were seen on this Jetson 2026-11-13."""
import fnmatch
import importlib.util
import os

D = os.path.expanduser("~/safestep")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


dev_feed = load("dev_feed", f"{D}/dev_v76/esp32/sensor_feed.py")
v75_feed = load("v75_feed", f"{D}/proto_v75/esp32/sensor_feed.py")
rx = load("rx", f"{D}/dev_v76/tof/tof_receiver.py")

ESP_ID = "/dev/serial/by-id/usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0"   # real (seen)
PICO_ID = "/dev/serial/by-id/usb-Raspberry_Pi_Pico_E6614103E7XXXXXX-if00"                         # ASSUMED name
fails = 0


def fake(devs):
    return lambda pat: sorted(d for d in devs if fnmatch.fnmatch(d, pat))


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'PASS' if ok else 'FAIL'} [SIMULATED] {name}: got {got} (want {want})")


cases = [
    ("ESP32 alone, as on 2026-11-13 (ttyUSB1)", [ESP_ID, "/dev/ttyUSB1"], ESP_ID, None),
    ("ESP32 + Pico", [ESP_ID, "/dev/ttyUSB0", PICO_ID, "/dev/ttyACM0"], ESP_ID, PICO_ID),
    ("ESP32 without by-id link + Pico", ["/dev/ttyUSB0", PICO_ID, "/dev/ttyACM0"], "/dev/ttyUSB0", PICO_ID),
    ("Pico alone (ESP32 unplugged)", [PICO_ID, "/dev/ttyACM0"], None, PICO_ID),
    ("nothing attached", [], None, None),
]
real_glob = rx.glob.glob
for name, devs, want_esp, want_pico in cases:
    check(f"dev feed, {name}", dev_feed.find_port(fake(devs)), want_esp)
    rx.glob.glob = fake(devs)
    try:
        check(f"Pico receiver, {name}", rx.find_port(), want_pico)
    finally:
        rx.glob.glob = real_glob

# the v7.5 defect, shown with the same fake list: v7.5 would take the Pico's ttyACM0
v75_feed.glob.glob = fake([ESP_ID, "/dev/ttyUSB0", PICO_ID, "/dev/ttyACM0"])
try:
    got = v75_feed.find_port()
finally:
    v75_feed.glob.glob = real_glob
if "globber" in v75_feed.find_port.__code__.co_varnames:
    check("v7.5 feed, ESP32 + Pico (port fix APPLIED to v7.5)", got, ESP_ID)
else:
    check("v7.5 feed, ESP32 + Pico (fix NOT applied: documents the DEFECT, takes the Pico)", got, "/dev/ttyACM0")
print("ALL PASSED" if not fails else f"{fails} FAILED")
