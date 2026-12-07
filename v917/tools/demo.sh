#!/bin/bash
# SafeStep v9.17 demo launcher (NOT VALIDATED). Needs no TV, no desktop login and no Wi-Fi.
#   demo.sh start [extra options]   start with the demo settings: spoken hazard layer, WILLEN at 100 %,
#                                   move left/right guidance, Buddy conversation ("hey buddy" / "bye")
#   demo.sh stop                    stop SafeStep and its own display
#   demo.sh status                  what is running, speaker, sensors, last lines of the log
#   demo.sh buddytest               like start, but warnings are NOT spoken (desk test of Buddy only; not for walking)
#   demo.sh plain                   fallback: v9.17 WITHOUT guidance and conversation (behaves like v9.16.1)
#   demo.sh say|scene|wake|sleep    Buddy from the laptop: demo.sh scene = describe the scene
#   demo.sh demomode [on|off]       DEMO MODE (owner 26 Nov), ON unless switched off: fault messages are written to
#                                   the log only (not spoken, not shown), the start says "SafeStep ready.", Buddy
#                                   describes the scene plainly. Takes effect at the next start.
B=~/safestep/dev_v917
DMF=~/safestep/config/demo_mode
DM=--demo-mode; [ "$(cat "$DMF" 2>/dev/null)" = off ] && DM=
dm_note() { if [ -n "$DM" ]; then echo "DEMO MODE: ON  (fault messages go to the log only; switch off: demo.sh demomode off)"
            else echo "DEMO MODE: OFF (fault messages are spoken and shown, as before; switch on: demo.sh demomode on)"; fi; }
case "${1:-}" in
  start) shift; dm_note; cd "$B" && bash start.sh --hazard-speak --sink-volume 100 --guide --converse --label-log $DM "$@" ;;
  buddytest) shift; dm_note; cd "$B" && SAFESTEP_QUIET_WARNINGS=1 bash start.sh --hazard-speak --sink-volume 100 --guide --converse --label-log $DM "$@" ;;
  plain) shift; dm_note; cd "$B" && bash start.sh --hazard-speak --sink-volume 100 --label-log $DM "$@" ;;
  demomode)
    case "${2:-}" in
      on|off) mkdir -p ~/safestep/config && echo "$2" > "$DMF"; DM=--demo-mode; [ "$2" = off ] && DM= ;;
      "") ;;
      *) echo "use: demo.sh demomode on | off" ;;
    esac
    dm_note; echo "(takes effect at the next: demo.sh stop, then demo.sh start)" ;;
  stop)  cd "$B" && bash stop.sh ;;
  status)
    echo "processes: $(pgrep -fc "$B/(detect_demo|buddy/buddy|esp32/sensor_feed|supervisor)\.py") (4 = all running; +1 with the chat model: $(pgrep -fc llama-server))"
    echo "speaker:   $(pactl list short sinks 2>/dev/null | grep -c a2dp_sink) WILLEN sink(s); ESP32: $(ls /dev/ttyUSB* 2>/dev/null || echo NOT CONNECTED)"
    dm_note
    echo "linger:    $(loginctl show-user "$(id -un)" -p Linger --value) (yes = sound survives unplugging the laptop)"
    L=$(ls -dt ~/safestep/logs/v917_* 2>/dev/null | head -1)
    [ -n "$L" ] && { echo "log: $L"; grep -E "STARTUP|SAY|ALERT|GUIDE|DEGRADED" "$L/demo.log" | grep -v "WOULD SAY" | tail -8 | cut -c1-170;
                     grep -E "CONVERSE|intent|weather|conversation" "$L/buddy.log" | tail -5 | cut -c1-170; } ;;
  say|scene|wake|sleep|status_spoken|repeat)
    n=$1; shift; [ "$n" = status_spoken ] && n=status
    python3 "$B/buddy/buddy_ctl.py" "$n" "$@" ;;
  *) sed -n 2,13p "$0" ;;
esac
