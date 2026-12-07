#!/bin/bash
# READ-ONLY: one timestamped line whenever the ESP32 USB link changes (device present, data fresh/stale,
# over-current counters), plus every kernel USB event on the hub. Changes nothing, never opens the port.
# usage: esp32_link_watch.sh   (log: ~/safestep/logs/esp32_link_watch.log)
LOG=~/safestep/logs/esp32_link_watch.log
H=$(grep -l soctherm_oc /sys/class/hwmon/*/name | xargs dirname)
journalctl -k -f -n 0 --no-pager 2>/dev/null | grep --line-buffered -E "usb 1-2\.[0-9]+:|cp210x|ttyUSB" \
  | while read -r l; do echo "$(date "+%F %T") KERNEL $l" >> $LOG; done &
prev=""
while true; do
  dev=$( [ -e /dev/ttyUSB0 ] && echo present || echo absent )
  port=$(for p in /sys/bus/usb/devices/1-2.*; do [ "$(cat $p/idVendor 2>/dev/null)" = "10c4" ] && basename $p; done)
  data=$(python3 -c "
import json,time
try:
    s=json.load(open(\"/dev/shm/safestep_sensors.json\"))
    age=time.monotonic()-float(s.get(\"last_line_mono\") or -1e9)
    print(\"fresh\" if age<3 else \"stale\", (s.get(\"problem\") or \"\").replace(\" \",\"_\"))
except Exception: print(\"none\")")
  oc="oc=$(cat $H/oc1_event_cnt),$(cat $H/oc2_event_cnt),$(cat $H/oc3_event_cnt)"
  cur="device=$dev port=${port:-none} data=$data $oc"
  [ "$cur" != "$prev" ] && echo "$(date "+%F %T") $cur" >> $LOG && prev="$cur"
  sleep 1
done
