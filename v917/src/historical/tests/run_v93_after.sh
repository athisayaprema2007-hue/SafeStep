#!/bin/bash
# v9.3 "after" sequence (software only; no camera, no sound): the delivery cases, every test file with provenance,
# then the real main loop once on 700 OLDER saved frames (no voice) to exercise the changed wiring.
E=~/safestep/checks/audit_v93
mkdir -p "$E"
cd ~/safestep/dev_v93/tests || exit 2
timeout 900 python3 test_delivery_v93.py > "$E/delivery_after_dev_v93.log" 2>&1
echo "after (dev_v93) delivery cases exit $?" >> "$E/STATUS.txt"
./run_tests_v92.sh ~/safestep/dev_v93 "$E/after"
echo "runner exit $?" >> "$E/STATUS.txt"
sed "s#safestep/rc_v90#safestep/dev_v93#" main_harness.py > /tmp/main_harness_v93.py
timeout -k 10 240 python3 /tmp/main_harness_v93.py ~/safestep/dev_v78/recordings/20261114-184631 0 700 > "$E/main_loop_saved_frames_dev_v93.log" 2>&1
echo "main loop exit $?" >> "$E/STATUS.txt"
echo "images written under dev_v93 during the run: $(find ~/safestep/dev_v93 -newer /tmp/main_harness_v93.py -name '*.jpg' | wc -l)" >> "$E/STATUS.txt"
echo SEQ_DONE >> "$E/STATUS.txt"
