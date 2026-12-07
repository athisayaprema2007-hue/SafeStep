#!/bin/bash
# v7.8 DEV replays (silent): shadow (warnings must equal v7.7) and apply (counterfactual, replay only).
R=~/safestep/recordings; T=~/safestep/dev_v78/tests/depth_replay.py
~/safestep/proto_v75/stop.sh --quiet
for spec in "20261113-164547::" "20261112-112535:11:27:00:11:34:00"; do
  clip=${spec%%:*}; rest=${spec#*:}
  if [ -n "$rest" ] && [ "$rest" != ":" ]; then from=${rest:0:8}; to=${rest:9:8}; W="--from-wall $from --to-wall $to"; tag=_walk; else W=""; tag=""; fi
  for mode in shadow apply; do
    extra=""; [ $mode = apply ] && extra=--prio-apply
    out=$R/$clip/depth_v78_${mode}${tag}
    echo "=== $clip $mode $W -> $out $(date +%T)"
    python3 $T $R/$clip $W $extra --out $out > $out.log 2>&1 || echo "FAILED (see $out.log)"
    tail -12 $out/summary.txt 2>/dev/null | grep -E "warnings:|prio shadow|depth inferences|age when"
  done
done
echo "=== v7.7 reference on the walk segment $(date +%T)"
python3 ~/safestep/dev_v77/tests/depth_replay.py $R/20261112-112535 --from-wall 11:27:00 --to-wall 11:34:00 --out $R/20261112-112535/depth_v77_walk_ref > $R/20261112-112535/depth_v77_walk_ref.log 2>&1; grep warnings: $R/20261112-112535/depth_v77_walk_ref/summary.txt
echo "done $(date +%T)"
