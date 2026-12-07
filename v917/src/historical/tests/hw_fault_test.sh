#!/bin/bash
# v7.5 real-hardware fault tests, voice MUTED (nothing plays), no ESP32 feed. Prints measured times.
P=~/safestep/proto_v75
oc() { cat /sys/class/hwmon/hwmon3/oc3_event_cnt 2>/dev/null; }
echo "oc3 before: $(oc)"
t0=$(date +%s.%N)
$P/start.sh --start-muted --no-sensors > /tmp/v75_start.txt 2>&1
L=$(readlink -f ~/safestep/logs/v75_latest)
hbfr() { python3 -c "import json;h=json.load(open(\"/dev/shm/safestep_heartbeat.json\"));print(h.get(\"pid\"),h.get(\"frames\",0),h.get(\"voice\"),h.get(\"keepalive\"))" 2>/dev/null; }
until [ "$(hbfr | awk "{print (\$2>0)}")" = 1 ]; do sleep 0.2; done
echo "startup: first frames $(echo "$(date +%s.%N) - $t0" | bc) s after start.sh; heartbeat: $(hbfr)"
cat /tmp/v75_start.txt | grep -E "STARTUP|processes"
sleep 60
echo "steady (60 s, buddy without model): $(grep " fps=" $L/demo.log | tail -25 | python3 -c "
import sys,re,statistics as s
f=[float(re.search(r\"fps=([\d.]+)\",l).group(1)) for l in sys.stdin]; print(f\"fps mean {s.mean(f):.1f} min {min(f):.1f} n={len(f)}\")")"
grep " fps=" $L/demo.log | tail -25 | grep -o "loop_ms=[0-9.]*" | cut -d= -f2 | python3 -c "import sys,statistics as s;v=[float(x) for x in sys.stdin];print(f\"loop_ms mean {s.mean(v):.1f} max {max(v):.1f}\")"
echo "keep-alive while muted: $(pgrep -fc "pacat .*safestep-keepalive") pacat process(es); sink: $(pactl list short sinks | grep bluez | cut -f2,5)"
echo "--- 1. demo hard crash (kill -9)"
D=$(pgrep -f "proto_v75/[d]etect_demo.py"); kill -9 $D; t=$(date +%s.%N)
until h=$(hbfr); [ "$(echo $h | awk "{print \$1}")" != "$D" ] && [ "$(echo $h | awk "{print (\$2>0)}")" = 1 ]; do sleep 0.2; done
echo "frames again $(echo "$(date +%s.%N) - $t" | bc) s after kill -9; heartbeat: $(hbfr)"
sleep 10
echo "--- 2. demo hang (kill -STOP)"
D=$(pgrep -f "proto_v75/[d]etect_demo.py"); kill -STOP $D; t=$(date +%s.%N)
until h=$(hbfr); [ "$(echo $h | awk "{print \$1}")" != "$D" ] && [ "$(echo $h | awk "{print (\$2>0)}")" = 1 ]; do sleep 0.2; done
echo "frames again $(echo "$(date +%s.%N) - $t" | bc) s after the hang began (detection at 10 s); old pid gone: $(ps -p $D >/dev/null && echo NO || echo yes)"
sleep 10
echo "--- 3. buddy crash (kill -9) while the demo runs"
B=$(pgrep -f "proto_v75/buddy/[b]uddy.py"); F0=$(hbfr | awk "{print \$2}"); kill -9 $B; sleep 8
echo "buddy new pid: $(pgrep -f "proto_v75/buddy/[b]uddy.py") (old $B); demo frames advanced: $F0 -> $(hbfr | awk "{print \$2}")"
grep -E "FAILURE|RECOVERED|started|SAID|would say" $L/supervisor.log | tail -12
echo "oc3 after: $(oc)"
echo HW_DONE
