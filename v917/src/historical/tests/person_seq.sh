#!/bin/bash
# Timed, Buddy-cued person placements for the depth tape check (2026-11-14). Cue times go to tape_check_cues.log.
C="python3 $HOME/safestep/dev_v77/tests/buddy_cue.py"
sleep 10
for spec in "1.5:one and a half" "3.0:three" "2.0:two" "2.5:two and a half"; do
  m=${spec%%:*}; words=${spec#*:}
  $C "please stand with your toes at the $words metre spot, facing the camera." --tag person_place_$m 2>&1 | tail -1
  sleep 15
  $C "hold still, recording." --tag person_rec_$m 2>&1 | tail -1
  sleep 20
done
$C "thank you. you can sit down. the test is finished." --tag person_end 2>&1 | tail -1
