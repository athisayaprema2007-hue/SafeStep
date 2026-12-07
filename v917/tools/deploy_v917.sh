#!/bin/bash
# Install v9.17 on the Jetson: copy dev_v916 (v9.16.1, left untouched) to dev_v917 and put the changed files in.
# usage: deploy_v917.sh   (after the bundle was unpacked to ~/safestep/v917_in/src)
set -eu
S=~/safestep
IN=$S/v917_in/src
K=$S/checks/audit_v917
mkdir -p "$K"
if [ ! -d "$S/dev_v917" ]; then
  rsync -a --exclude logs --exclude __pycache__ "$S/dev_v916/" "$S/dev_v917/"
  mkdir -p "$S/dev_v917/logs"
  echo "dev_v917 created from dev_v916"
  ( cd "$S/dev_v916" && sha256sum detect_demo.py supervisor.py route_guidance.py start.sh stop.sh hazard_layer.py \
      buddy/buddy.py buddy/buddy_ctl.py buddy/responders.py ) > "$K/HASHES_before_from_dev_v916.txt"
fi
for f in detect_demo.py supervisor.py route_guidance.py start.sh stop.sh buddy/buddy.py buddy/buddy_ctl.py \
         buddy/responders.py buddy/weather.py tests/test_v917.py; do
  sed -i 's/\r$//' "$IN/$f"
  cp "$IN/$f" "$S/dev_v917/$f"
done
chmod +x "$S/dev_v917/start.sh" "$S/dev_v917/stop.sh" "$S/dev_v917/buddy/buddy_ctl.py"
( cd "$S/dev_v917" && sha256sum detect_demo.py supervisor.py route_guidance.py start.sh stop.sh hazard_layer.py \
    buddy/buddy.py buddy/buddy_ctl.py buddy/responders.py buddy/weather.py tests/test_v917.py ) | tee "$K/HASHES_dev_v917.txt"
ls -la "$S/dev_v917" | grep -- "->" || true
ls -la "$S/dev_v917/buddy" | grep -- "->" || true
echo "dev_v916 unchanged check:"; ( cd "$S/dev_v916" && sha256sum -c "$K/HASHES_before_from_dev_v916.txt" 2>&1 | grep -vc ": OK" || true )
