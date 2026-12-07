#!/bin/bash
# v7.5: replay DEVELOPMENT recordings through live v7.2 and the v7.5 prototype; compare alerts (no voice, no window)
O=~/safestep/logs/v75_regression; mkdir -p $O
cd ~/safestep/proto_v75/tests
for clip in 20261111-200430 20261111-201317; do
  for mod in ~/safestep/detect_demo.py ~/safestep/proto_v75/detect_demo.py; do
    tag=$(basename $(dirname $mod))
    echo "=== $clip $tag start $(date +%T)"
    timeout 1800 python3 replay_clip.py ~/safestep/recordings/$clip --module $mod --floor > $O/${clip}_${tag}.txt 2>&1
    echo "exit $? end $(date +%T)"
    cp ~/safestep/recordings/$clip/alerts_detect_demo.csv $O/${clip}_${tag}.csv 2>/dev/null
  done
done
echo REGRESSION_DONE
