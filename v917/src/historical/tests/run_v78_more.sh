#!/bin/bash
# v7.8 DEV: shadow-only replays of the remaining development recordings, to find contested selections.
R=~/safestep/recordings; T=~/safestep/dev_v78/tests/depth_replay.py
pgrep -f 'proto_v75/[d]etect_demo.py' >/dev/null && ~/safestep/proto_v75/stop.sh --quiet
for clip in 20261111-200430 20261111-201317 20261111-222520 20261111-224745 20261113-153906 20261113-163119 20261113-163931; do
  out=$R/$clip/depth_v78_shadow
  echo "=== $clip $(date +%T)"
  python3 $T $R/$clip --out $out > $out.log 2>&1 || echo "FAILED (see $out.log)"
  grep -E "^warnings:|prio shadow" $out/summary.txt 2>/dev/null
done
echo "done $(date +%T)"
