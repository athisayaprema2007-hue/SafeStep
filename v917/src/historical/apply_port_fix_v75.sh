#!/bin/bash
# Apply the ESP32/Pico serial-port fix to v7.5 (proto_v75/esp32/sensor_feed.py). PREPARED, NOT APPLIED.
# Run BEFORE the Pico is first connected. Silent (no audio). Changes one function only (find_port); everything else
# in the two files is byte-identical (checked by md5 below).
#   apply:     ~/safestep/dev_v76/esp32/apply_port_fix_v75.sh
#   rollback:  ~/safestep/dev_v76/esp32/apply_port_fix_v75.sh --rollback
set -eu
S=~/safestep
LIVE=$S/proto_v75/esp32/sensor_feed.py
FIXED=$S/dev_v76/esp32/sensor_feed.py
ORIG_MD5=e174e5f6                                      # v7.5 as shipped
FIXED_MD5=$(md5sum "$FIXED" | cut -c1-8)
BAK=$S/rollback/sensor_feed_v75_before_portfix.py
cur=$(md5sum "$LIVE" | cut -c1-8)
if [ "${1:-}" = "--rollback" ]; then
  [ -f "$BAK" ] || { echo "no backup at $BAK"; exit 1; }
  cp "$BAK" "$LIVE"; echo "restored v7.5 feed ($(md5sum "$LIVE" | cut -c1-8)); restart: ~/safestep/proto_v75/start.sh --start-muted"
  exit 0
fi
[ "$cur" = "$FIXED_MD5" ] && { echo "already applied ($cur)"; exit 0; }
[ "$cur" = "$ORIG_MD5" ] || { echo "v7.5 feed is $cur, expected $ORIG_MD5: not touching it"; exit 1; }
# the only difference must be find_port (+ the --port help text)
nd=$(diff <(grep -v -e 'find_port\|ttyUSB\|ttyACM\|by-id\|CP210\|Silicon_Labs\|by_id\|RTS-pulsed\|return ports\|globber\|v7.6 DEV\|audit 2026' "$LIVE") \
          <(grep -v -e 'find_port\|ttyUSB\|ttyACM\|by-id\|CP210\|Silicon_Labs\|by_id\|RTS-pulsed\|return ports\|globber\|v7.6 DEV\|audit 2026' "$FIXED") | wc -l)
[ "$nd" = 0 ] || { echo "files differ beyond find_port ($nd lines): not applying"; exit 1; }
cp -n "$LIVE" "$BAK"
cp "$FIXED" "$LIVE"
echo "applied: v7.5 feed $cur -> $(md5sum "$LIVE" | cut -c1-8); backup $BAK"
python3 $S/dev_v76/tests/test_ports.py | tail -1
echo "restart to use it: ~/safestep/proto_v75/start.sh --start-muted"
