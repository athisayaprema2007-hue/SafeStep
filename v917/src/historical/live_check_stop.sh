#!/bin/bash
# Stop the v7.6c DEV live check and restart v7.5 with the voice muted.
pkill -TERM -f 'dev_v76/[d]etect_demo.py'; pkill -TERM -f 'dev_v76/esp32/[s]ensor_feed.py'
for i in $(seq 1 20); do pgrep -f 'dev_v76/[d]etect_demo.py' >/dev/null || break; sleep 0.5; done
pkill -KILL -f 'dev_v76/[d]etect_demo.py' 2>/dev/null
echo "v7.6c DEV stopped"; ~/safestep/proto_v75/start.sh --start-muted
