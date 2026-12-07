#!/bin/bash
# SafeStep v9.17, folder dev_v917 (NOT VALIDATED): start THIS build under its own supervisor. The build is the folder this script
# is in; nothing here names another build.
#   start.sh --check [options]   print the build, the exact commands and the file hashes. STARTS AND STOPS NOTHING.
#   start.sh [--start-muted] [--no-depth] [--no-buddy] [--no-sensors] [--snapshots DIR] [--hazard-speak]
#            [--guide] [--converse] [--speak-distance --distance-scale S]      (v9.17, all OFF by default)
# v9.17: needs NO TV and NO desktop login. If nobody is logged in on the desktop, it opens its own display
# (a plain Xorg process on :1, stopped again by stop.sh) and tells you if sound would stop when you disconnect.
# Images are saved only with --snapshots DIR (or --check-log). New-layer speech only with --hazard-speak.
# Starting stops any other SafeStep build first (it would hold the camera); what was stopped is listed.
set -u
P=$(dirname "$(realpath "${BASH_SOURCE[0]}")")
CHECK=0; DEPTH=--depth; ARGS=(); NOBT=0
for a in "$@"; do
  case "$a" in --check) CHECK=1 ;; --no-depth) DEPTH= ;; --no-speaker-connect) NOBT=1 ;; *) ARGS+=("$a") ;; esac
done
if [ "$CHECK" = 1 ]; then
  echo "BUILD $P (SafeStep v9.17)"
  for f in supervisor.py detect_demo.py hazard_layer.py voice_cache.py obstacle_proposals.py; do
    echo "sha256 $(sha256sum "$P/$f" | cut -c1-64)  $f"
  done
  echo "SUPERVISOR COMMAND python3 -u $P/supervisor.py --log-dir <new log folder> $DEPTH ${ARGS[*]}"
  echo "DEMO COMMAND (from supervisor.py --dry-run):"
  python3 "$P/supervisor.py" --dry-run $DEPTH "${ARGS[@]}" 2>&1 | sed 's/^/  /'
  echo "OTHER SAFESTEP PROCESSES RUNNING NOW (a real start would stop these): $(pgrep -af 'safestep/[^ /]+/(supervisor|detect_demo)\.py' | grep -v pgrep | grep -vc "^$" )"
  echo "NOTHING STARTED, NOTHING STOPPED (launch check only; the camera was not opened)"
  exit 0
fi
export DISPLAY=:1 XAUTHORITY=/run/user/$(id -u)/gdm/Xauthority XDG_RUNTIME_DIR=/run/user/$(id -u)
# v9.17: sound after the laptop disconnects. The sound service belongs to the login; without 'linger' it stops
# about 10 s after the last connection closes when nobody is logged in on the desktop.
if [ "$(loginctl show-user "$(id -un)" -p Linger --value 2>/dev/null)" != "yes" ] && \
   ! loginctl list-sessions --no-legend 2>/dev/null | grep -q " $(id -un) .*seat0"; then
  echo "SOUND WARNING: 'linger' is off and nobody is logged in on the desktop: keep this connection OPEN, or the"
  echo "  sound stops when the laptop disconnects. One-time fix:  loginctl enable-linger"
fi
# v9.17: connect the paired loudspeaker and choose its music profile (was done by hand before each run)
BT=50:5E:5C:19:C3:E1; CARD=bluez_card.${BT//:/_}
if [ "$NOBT" = 0 ]; then
  for i in 1 2 3; do
    pactl list short sinks 2>/dev/null | grep -q "bluez_sink.${BT//:/_}.a2dp_sink" && break
    timeout 12 bluetoothctl connect "$BT" > /dev/null 2>&1; sleep 3
    pactl set-card-profile "$CARD" a2dp_sink > /dev/null 2>&1; sleep 1
  done
  if pactl list short sinks 2>/dev/null | grep -q "bluez_sink.${BT//:/_}.a2dp_sink"; then echo "SPEAKER: WILLEN connected (music profile)"
  else echo "SPEAKER WARNING: WILLEN not connected. Is it switched on? SafeStep keeps trying and will say so."; fi
fi
# stop every other SafeStep process, whatever build it belongs to (pattern on the process, not a list of builds)
for pid in $(pgrep -f "$HOME/safestep/([^ /]+/)?(supervisor|detect_demo|buddy/buddy|esp32/sensor_feed)\.py"); do
  cmd=$(tr '\0' ' ' < /proc/$pid/cmdline 2>/dev/null)
  case "$cmd" in *"$P/"*) ;; *) echo "stopping other SafeStep process $pid: ${cmd:0:90}"; kill -TERM "$pid" 2>/dev/null ;; esac
done
"$P/stop.sh" --quiet --keep-display
sleep 1
# v9.17: no TV, no desktop login needed. Without a desktop session there is no display :1, so try to open our own
# (kept open across restarts; closed by stop.sh). If that fails too, SafeStep still starts: it then runs without a
# picture (25 Nov: the display had been a reason for the detector not to start).
xalive() { [ -S /tmp/.X11-unix/X1 ] && DISPLAY=:1 timeout 5 xdpyinfo > /dev/null 2>&1; }
if xalive; then
  echo "DISPLAY: using the existing display :1"
else
  mkdir -p /tmp/safestep
  for try in 1 2 3; do
    setsid nohup Xorg :1 vt8 -noreset -nolisten tcp > /tmp/safestep/xorg1.log 2>&1 < /dev/null &
    echo $! > /tmp/safestep/xorg1.pid
    for i in $(seq 1 12); do xalive && break; kill -0 "$(cat /tmp/safestep/xorg1.pid)" 2>/dev/null || break; sleep 0.5; done
    sleep 1
    xalive && break
    kill "$(cat /tmp/safestep/xorg1.pid)" 2>/dev/null; sleep 2
  done
  if xalive; then echo "DISPLAY: no desktop login found; opened SafeStep's own display :1"
  else echo "DISPLAY: none available (no TV / login). SafeStep runs WITHOUT a picture; warnings and Buddy are unchanged."
       rm -f /tmp/safestep/xorg1.pid; fi
fi
mkdir -p /tmp/safestep
L=$HOME/safestep/logs/v917_$(date +%Y%m%d-%H%M%S)
mkdir -p "$L"
setsid nohup python3 -u "$P/supervisor.py" --log-dir "$L" $DEPTH "${ARGS[@]}" > "$L/supervisor.log" 2>&1 < /dev/null &
echo "SafeStep v9.17 ($(basename "$P")) supervisor: started (pid $!); logs in $L"
for i in $(seq 1 40); do sleep 1; grep -q "STARTUP" "$L/demo.log" 2>/dev/null && break; done
sleep 2
grep -E "STARTUP|VERSION|image saving|depth:" "$L/demo.log" 2>/dev/null | tail -12
echo "processes of this build: $(pgrep -fc "$P/(detect_demo|buddy/buddy|esp32/sensor_feed|supervisor)\.py")"
