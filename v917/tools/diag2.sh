#!/bin/bash
# v9.17 diagnosis 2 (silent): which serial speed gives readable ESP32 text; what kills the own display in start.sh
cd ~/safestep/dev_v917
echo "== start.sh 25-75"; sed -n 25,75p start.sh | cut -c1-200
echo "== stop.sh"; grep -n -i -E "xorg|pkill|kill" stop.sh | cut -c1-200
echo "== usb"; lsusb | grep -v -i "hub"; ls -la /dev/serial/by-id/ 2>/dev/null
timeout 60 python3 - <<'EOF'
import serial, time
for baud in (115200, 38400, 9600, 57600, 74880, 19200, 230400):
    s = serial.Serial(); s.port, s.baudrate, s.timeout = "/dev/ttyUSB0", baud, 0.2
    s.dtr = False; s.rts = False
    try:
        s.open()
    except Exception as e:
        print(baud, "open failed", e); continue
    t = time.time(); b = b""
    while time.time() - t < 2.5: b += s.read(4096)
    s.close()
    printable = sum(1 for c in b if 32 <= c < 127 or c in (10, 13))
    print(baud, len(b), "bytes, printable %.0f%%" % (100.0 * printable / max(1, len(b))), repr(b[:160]))
EOF
echo "== last good sensor log"; ls -dt ~/safestep/logs/*/ | while read d; do f=$d/sensor_feed.log; [ -f "$f" ] && grep -l "S3(front)=[0-9]" "$f" 2>/dev/null; done | head -3
