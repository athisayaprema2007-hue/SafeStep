#!/bin/bash
# v9.3 final evidence run (software only; no camera, no sound): BEFORE on dev_v92 (read only), then AFTER on dev_v93.
E=~/safestep/checks/audit_v93
mkdir -p "$E"
cd ~/safestep/dev_v93/tests || exit 2
SAFESTEP_BUILD=$HOME/safestep/dev_v92 timeout 900 python3 test_delivery_v93.py > "$E/delivery_before_dev_v92.log" 2>&1
echo "before (dev_v92) delivery cases exit $?" > "$E/STATUS.txt"
./run_v93_after.sh
