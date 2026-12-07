#!/bin/bash
# ONE comparison, saved footage only: the 11:12:30-11:16:00 section, deterministic, once with the RC's code and once
# with dev_v91's, both through the SAME replay tool (dev_v91/tests/depth_replay.py), each writing provenance.json.
R=~/safestep/eval_recordings/placements_20261115-111232
cd ~/safestep/dev_v91/tests
for v in rc_v90 dev_v91; do
  rm -rf /tmp/cmp_$v
  timeout -k 10 900 python3 depth_replay.py $R --module ~/safestep/$v/detect_demo.py --hazard --sync \
    --from-wall 11:12:30 --to-wall 11:16:00 --out /tmp/cmp_$v > /tmp/cmp_$v.log 2>&1
  echo "$v exit $?"
done
echo CMP_DONE
