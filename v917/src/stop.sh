#!/bin/bash
# Stop THIS build (the folder this script is in): its supervisor and everything it started. Signals nothing else.
#   stop.sh [--quiet] [--restore-v75]     --restore-v75: afterwards start the stable v7.5 prototype, voice MUTED
Q=0; R=0
for a in "$@"; do [ "$a" = "--quiet" ] && Q=1; [ "$a" = "--restore-v75" ] && R=1; done
say() { [ "$Q" = 1 ] || echo "$@"; }
P=$(dirname "$(realpath "${BASH_SOURCE[0]}")")
mine() { pgrep -f "$P/$1"; }
for pid in $(mine 'supervisor\.py'); do kill -TERM "$pid" 2>/dev/null; done
for i in $(seq 1 30); do [ -z "$(mine 'supervisor\.py')" ] && break; sleep 0.5; done
for pat in 'detect_demo\.py' 'buddy/buddy\.py' 'esp32/sensor_feed\.py' 'supervisor\.py'; do
  pids=$(mine "$pat"); [ -z "$pids" ] && continue
  kill -TERM $pids 2>/dev/null; sleep 2
  pids=$(mine "$pat"); [ -n "$pids" ] && kill -KILL $pids 2>/dev/null
done
say "$(basename "$P") stopped (processes of this build left: $(pgrep -fc "$P/(detect_demo|buddy/buddy|esp32/sensor_feed|supervisor)\.py"))"
# v9.17: stop the display start.sh opened itself (only that one: its pid was written by start.sh)
if [ -f /tmp/safestep/xorg1.pid ] && [[ " $* " != *" --keep-display "* ]]; then
  xp=$(cat /tmp/safestep/xorg1.pid); xc=$(tr '\0' ' ' < /proc/$xp/cmdline 2>/dev/null)
  case "$xc" in *Xorg*":1"*) kill -TERM "$xp" 2>/dev/null; say "SafeStep's own display stopped" ;; esac
  rm -f /tmp/safestep/xorg1.pid
fi
[ "$R" = 1 ] && "$HOME/safestep/proto_v75/start.sh" --start-muted   # RESTORE: the one documented rollback target
exit 0
