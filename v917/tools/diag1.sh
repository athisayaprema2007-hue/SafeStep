#!/bin/bash
# v9.17 diagnosis (silent: no camera, no microphone, no sound): own display + raw ESP32 bytes
echo "== old xorg log"; cat /tmp/safestep/xorg1.log | tail -12
export DISPLAY=:1 XDG_RUNTIME_DIR=/run/user/$(id -u)
setsid nohup Xorg :1 vt8 -noreset -nolisten tcp > /tmp/safestep/xorg1_diag.log 2>&1 < /dev/null &
XP=$!
for i in $(seq 1 20); do [ -S /tmp/.X11-unix/X1 ] && break; sleep 0.5; done
ls -la /tmp/.X11-unix/
echo "== xorg alive: $(kill -0 $XP 2>/dev/null && echo yes || echo no)"
tail -8 /tmp/safestep/xorg1_diag.log
for xa in "/run/user/$(id -u)/gdm/Xauthority" ""; do
  echo "== XAUTHORITY='$xa' (exists: $([ -e "$xa" ] && echo yes || echo no))"
  if [ -n "$xa" ]; then export XAUTHORITY=$xa; else unset XAUTHORITY; fi
  timeout 10 python3 -c "
import cv2, numpy as np
cv2.namedWindow('t', cv2.WINDOW_NORMAL); cv2.imshow('t', np.zeros((50,50,3),np.uint8)); cv2.waitKey(200); print('window OK')" 2>&1 | tail -2
done
kill $XP 2>/dev/null; sleep 1
echo "== raw ESP32, 5 s"
timeout 12 python3 - <<'EOF'
import serial, time
s = serial.Serial(); s.port, s.baudrate, s.timeout = "/dev/ttyUSB0", 115200, 0.2
s.dtr = False; s.rts = False
s.open(); t = time.time(); b = b""
while time.time() - t < 5: b += s.read(4096)
print(len(b), "bytes"); print(repr(b[:400]))
EOF
dmesg 2>/dev/null | grep -i -E "ttyUSB|cp210|ch34|usb 1-" | tail -8
