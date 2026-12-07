#!/usr/bin/env python3
"""Silent ESP32 check: read the boot text at 115200 and whatever follows, then try other speeds WITHOUT re-opening
the port (re-opening resets the board). Nothing is written to the board."""
import serial
import time

s = serial.Serial()
s.port, s.baudrate, s.timeout = "/dev/ttyUSB0", 115200, 0.2
s.dtr = False
s.rts = False
s.open()


def grab(sec):
    t = time.time()
    b = b""
    while time.time() - t < sec:
        b += s.read(4096)
    return b


def show(tag, b, n=700):
    pr = sum(1 for c in b if 32 <= c < 127 or c in (10, 13))
    print(f"--- {tag}: {len(b)} bytes, printable {100.0 * pr / max(1, len(b)):.0f}%")
    print(repr(b[:n]))


show("115200 first 4 s (boot text)", grab(4), 1500)
show("115200 next 4 s", grab(4), 500)
for baud in (38400, 9600, 57600, 19200, 74880, 230400, 460800, 921600):
    s.baudrate = baud
    s.reset_input_buffer()
    show(f"{baud} for 2.5 s", grab(2.5), 200)
