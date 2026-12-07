#!/bin/bash
# v7.6 DEV vs v7.5 on DEVELOPMENT recordings only (replay, no voice). CSVs + summaries in logs/v76_compare/
O=~/safestep/logs/v76_compare; mkdir -p $O
cd ~/safestep/dev_v76/tests
run() {   # clip, version-dir
  local clip=$1 ver=$2
  echo "=== $clip $ver start $(date +%T)" >> $O/progress.txt
  timeout 3600 python3 replay_clip.py ~/safestep/recordings/$clip --module ~/safestep/$ver/detect_demo.py --floor \
    > $O/${clip}_${ver}.txt 2>&1
  cp ~/safestep/recordings/$clip/alerts_detect_demo.csv $O/${clip}_${ver}.csv 2>/dev/null
  echo "    end $(date +%T): $(grep "alerts over" $O/${clip}_${ver}.txt)" >> $O/progress.txt
}
# today the recordings live in proto_v75/recordings; link them so replay_clip finds them
for c in 20261113-153906 20261113-163119 20261113-163931 20261113-164547; do
  [ -e ~/safestep/recordings/$c ] || ln -s ~/safestep/proto_v75/recordings/$c ~/safestep/recordings/$c
done
for c in 20261113-164547 20261113-163931 20261113-163119 20261113-153906; do run $c proto_v75; run $c dev_v76; done
echo "PART1_DONE $(date +%T)" >> $O/progress.txt
for c in 20261111-200430 20261111-201317; do run $c dev_v76; done
echo "PART2_DONE $(date +%T)" >> $O/progress.txt
run 20261112-112535 proto_v75; run 20261112-112535 dev_v76
echo "ALL_DONE $(date +%T)" >> $O/progress.txt
