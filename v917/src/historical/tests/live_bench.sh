#!/bin/bash
# v7.7 DEV live benchmark, SILENT (voice muted throughout; WILLEN volume is set to 80 % by the demo, nothing plays).
# A: v7.7 with depth + Buddy + ESP32 feed, B: same without depth. Then recovery checks on v7.7 (crash, freeze,
# second instance). Ends by restoring v7.5 muted. Output: ~/safestep/logs/v77_bench/
S=${1:-150}
O=~/safestep/logs/v77_bench; mkdir -p $O; : > $O/progress.txt
oc() { echo "oc1=$(cat /sys/class/hwmon/hwmon3/oc1_event_cnt) oc2=$(cat /sys/class/hwmon/hwmon3/oc2_event_cnt) oc3=$(cat /sys/class/hwmon/hwmon3/oc3_event_cnt)"; }
run() {   # name, extra args
  echo "== $1 start $(date +%T) $(oc)" >> $O/progress.txt
  ~/safestep/dev_v77/start.sh --start-muted $2 > $O/$1_start.txt 2>&1
  L=$(ls -dt ~/safestep/logs/v77_2* | head -1); echo "$1 logs $L" >> $O/progress.txt
  sleep 20                                          # warm-up (engines, voice cache, first depth maps)
  tegrastats --interval 1000 > $O/$1_tegrastats.txt & TP=$!
  sleep $S
  kill $TP
  cp $L/demo.log $O/$1_demo.log; cp $L/supervisor.log $O/$1_supervisor.log 2>/dev/null
  echo "$1 hb: $(cat /dev/shm/safestep_heartbeat.json)" >> $O/progress.txt
  echo "== $1 end $(date +%T) $(oc)" >> $O/progress.txt
}
run A_depth ""
~/safestep/dev_v77/stop.sh --quiet; sleep 3
run B_nodepth "--no-depth"
~/safestep/dev_v77/stop.sh --quiet; sleep 3
# recovery checks on the full build
echo "== R start $(date +%T)" >> $O/progress.txt
~/safestep/dev_v77/start.sh --start-muted --no-speak > $O/R_start.txt 2>&1
L=$(ls -dt ~/safestep/logs/v77_2* | head -1); sleep 25
second=$(timeout 20 python3 -u ~/safestep/dev_v77/supervisor.py --start-muted --no-speak --log-dir /tmp/v77_second 2>&1 | tail -2 | tr "\n" " ")
echo "R second instance: $second" >> $O/progress.txt
p=$(pgrep -f "dev_v77/[d]etect_demo.py"); t=$(date +%s.%N); kill -9 $p
for i in $(seq 1 120); do sleep 0.25; n=$(python3 -c "import json;h=json.load(open(\"/dev/shm/safestep_heartbeat.json\"));print(h.get(\"pid\"),h.get(\"frames\",0))" 2>/dev/null); set -- $n; [ "$1" != "$p" ] && [ "${2:-0}" -gt 0 ] 2>/dev/null && break; done
echo "R crash (kill -9 demo): frames again after $(echo "$(date +%s.%N) - $t" | bc) s, new pid $1" >> $O/progress.txt
sleep 15
p=$(pgrep -f "dev_v77/[d]etect_demo.py"); t=$(date +%s.%N); kill -STOP $p
for i in $(seq 1 160); do sleep 0.25; n=$(python3 -c "import json;h=json.load(open(\"/dev/shm/safestep_heartbeat.json\"));print(h.get(\"pid\"),h.get(\"frames\",0))" 2>/dev/null); set -- $n; [ "$1" != "$p" ] && [ "${2:-0}" -gt 0 ] 2>/dev/null && break; done
echo "R freeze (SIGSTOP demo): frames again after $(echo "$(date +%s.%N) - $t" | bc) s, new pid $1" >> $O/progress.txt
sleep 10
echo "R depth after restarts: $(grep -c "depth: engine ready" $L/demo.log) engine loads; hb $(cat /dev/shm/safestep_heartbeat.json)" >> $O/progress.txt
cp $L/demo.log $O/R_demo.log; cp $L/supervisor.log $O/R_supervisor.log 2>/dev/null
~/safestep/dev_v77/stop.sh --restore-v75 > $O/restore.txt 2>&1
echo "ALL_DONE $(date +%T) $(oc) voice=$(python3 -c "import json;print(json.load(open(\"/dev/shm/safestep_heartbeat.json\")).get(\"voice\"))")" >> $O/progress.txt
