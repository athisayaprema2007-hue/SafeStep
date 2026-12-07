"""v9.17: start.sh / stop.sh no longer need a TV or a desktop login. Usage: patch_start.py BUILD_DIR"""
import os
import sys

B = sys.argv[1]
p = os.path.join(B, "start.sh")
s = open(p, encoding="utf-8", newline="").read()
if "own display" in s:
    sys.exit("already patched")


def rep(a, b, n=1):
    global s
    assert s.count(a) == n, (a[:70], s.count(a))
    s = s.replace(a, b)


rep("# SafeStep v9.16.1, folder dev_v916 (NOT VALIDATED)", "# SafeStep v9.17, folder dev_v917 (NOT VALIDATED)")
rep('echo "BUILD $P (SafeStep v9.16.1)"', 'echo "BUILD $P (SafeStep v9.17)"')
rep("L=$HOME/safestep/logs/v9161_$(date", "L=$HOME/safestep/logs/v917_$(date")
rep('echo "SafeStep v9.16.1 ($(basename "$P")) supervisor: started', 'echo "SafeStep v9.17 ($(basename "$P")) supervisor: started')
rep("#   start.sh [--start-muted] [--no-depth] [--no-buddy] [--no-sensors] [--snapshots DIR] [--hazard-speak]\n",
    "#   start.sh [--start-muted] [--no-depth] [--no-buddy] [--no-sensors] [--snapshots DIR] [--hazard-speak]\n"
    "#            [--guide] [--converse] [--speak-distance --distance-scale S]      (v9.17, all OFF by default)\n"
    "# v9.17: needs NO TV and NO desktop login. If nobody is logged in on the desktop, it opens its own display\n"
    "# (a plain Xorg process on :1, stopped again by stop.sh) and tells you if sound would stop when you disconnect.\n")
rep('''export DISPLAY=:1 XAUTHORITY=/run/user/$(id -u)/gdm/Xauthority XDG_RUNTIME_DIR=/run/user/$(id -u)
''', '''export DISPLAY=:1 XAUTHORITY=/run/user/$(id -u)/gdm/Xauthority XDG_RUNTIME_DIR=/run/user/$(id -u)
# v9.17: no TV, no desktop login needed. Without a desktop session there is no display :1, so open our own display.
if [ ! -S /tmp/.X11-unix/X1 ]; then
  mkdir -p /tmp/safestep
  setsid nohup Xorg :1 vt8 -noreset -nolisten tcp > /tmp/safestep/xorg1.log 2>&1 < /dev/null &
  echo $! > /tmp/safestep/xorg1.pid
  for i in $(seq 1 20); do [ -S /tmp/.X11-unix/X1 ] && break; sleep 0.5; done
  if [ -S /tmp/.X11-unix/X1 ]; then echo "DISPLAY: no desktop login found; opened SafeStep's own display :1"
  else echo "DISPLAY: could not open a display (see /tmp/safestep/xorg1.log); SafeStep cannot start"; exit 4; fi
else
  echo "DISPLAY: using the existing display :1"
fi
# v9.17: sound after the laptop disconnects. The sound service belongs to the login; without 'linger' it stops
# about 10 s after the last connection closes when nobody is logged in on the desktop.
if [ "$(loginctl show-user "$(id -un)" -p Linger --value 2>/dev/null)" != "yes" ] && \\
   ! loginctl list-sessions --no-legend 2>/dev/null | grep -q " $(id -un) .*seat0"; then
  echo "SOUND WARNING: 'linger' is off and nobody is logged in on the desktop: keep this connection OPEN, or the"
  echo "  sound stops when the laptop disconnects. One-time fix:  loginctl enable-linger"
fi
# v9.17: connect the paired loudspeaker and choose its music profile (was done by hand before each run)
BT=50:5E:5C:19:C3:E1; CARD=bluez_card.${BT//:/_}
for a in "${ARGS[@]}"; do case "$a" in --no-speaker-connect) BT= ;; esac; done
ARGS=("${ARGS[@]/--no-speaker-connect}"); ARGS=(${ARGS[@]+"${ARGS[@]}"})
if [ -n "$BT" ]; then
  for i in 1 2 3; do
    pactl list short sinks 2>/dev/null | grep -q "bluez_sink.${BT//:/_}.a2dp_sink" && break
    timeout 12 bluetoothctl connect "$BT" > /dev/null 2>&1; sleep 3
    pactl set-card-profile "$CARD" a2dp_sink > /dev/null 2>&1; sleep 1
  done
  if pactl list short sinks 2>/dev/null | grep -q "bluez_sink.${BT//:/_}.a2dp_sink"; then echo "SPEAKER: WILLEN connected (music profile)"
  else echo "SPEAKER WARNING: WILLEN not connected. Is it switched on? SafeStep keeps trying and will say so."; fi
fi
''')
open(p, "w", encoding="utf-8", newline="").write(s)

p = os.path.join(B, "stop.sh")
s = open(p, encoding="utf-8", newline="").read()
rep('''[ "$R" = 1 ] && "$HOME/safestep/proto_v75/start.sh" --start-muted''',
    '''# v9.17: stop the display start.sh opened itself (only that one: its pid was written by start.sh)
if [ -f /tmp/safestep/xorg1.pid ]; then
  xp=$(cat /tmp/safestep/xorg1.pid); xc=$(tr '\\0' ' ' < /proc/$xp/cmdline 2>/dev/null)
  case "$xc" in *Xorg*":1"*) kill -TERM "$xp" 2>/dev/null; say "SafeStep's own display stopped" ;; esac
  rm -f /tmp/safestep/xorg1.pid
fi
[ "$R" = 1 ] && "$HOME/safestep/proto_v75/start.sh" --start-muted''')
open(p, "w", encoding="utf-8", newline="").write(s)
print("start.sh and stop.sh patched")
