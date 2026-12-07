# SafeStep v7.5 PROTOTYPE: exact commands (2026-11-13)

NOT VALIDATED: do not rely on it for walking. Run on the Jetson (from the laptop: prefix with
`ssh athisayacherub@192.168.55.1 '...'`). Every start script first stops any other SafeStep version.
If the laptop-Jetson USB link stops passing data (seen 12:36 and 13:41 on 2026-11-13: both ends "connected",
Jetson usb0 receives nothing), use the home Wi-Fi instead: `ssh athisayacherub@jetson-orin.local '...'`.
SafeStep itself does not use that link.

## Start
| What | Command |
|---|---|
| Start, voice ON | `~/safestep/proto_v75/start.sh` |
| Start, voice MUTED (the usual for checks) | `~/safestep/proto_v75/start.sh --start-muted` |
| Options (add to either) | `--no-buddy` (no Buddy) · `--chat` (Buddy conversation model; frozen feature) · `--no-sensors` (no ESP32 feed) |

The supervisor starts the ESP32 feed, Buddy (fixed commands) and the demo; sets WILLEN to 80 % at start-up and
after every reconnection (`--sink-volume 80`, change it with e.g. `--sink-volume 75`).
Keep-alive: ENABLED by default; it plays only while the voice is ON (nothing while muted). To disable it, start
the demo with `--no-keepalive` (not exposed in start.sh; edit supervisor.py demo_cmd).

## While running
| What | Command |
|---|---|
| Mute / unmute (toggle) | `kill -USR1 $(pgrep -f 'proto_v75/[d]etect_demo.py')` |
| Stop the current phrase | `kill -USR2 $(pgrep -f 'proto_v75/[d]etect_demo.py')` |
| Voice / fps / camera state | `cat /dev/shm/safestep_heartbeat.json` |
| Component states, restarts | `cat /dev/shm/safestep_supervisor.json` |
| Logs | `ls ~/safestep/logs/v75_latest/` (supervisor.log, demo.log, buddy.log, sensor_feed.log) |
| Volume back to 80 % by hand | `pactl set-sink-volume @DEFAULT_SINK@ 80%` |

## Stop
`~/safestep/proto_v75/stop.sh`  (prints "SafeStep v7.5 stopped (left running: 0)")

## Rollback
| To | Commands |
|---|---|
| Live v7.2 (unchanged) | `~/safestep/proto_v75/stop.sh` then `~/safestep/run_demo.sh --floor --sensors --audio-prefer bluez --start-muted` |
| Dev v7.4 | `~/safestep/proto_v75/stop.sh` then `~/safestep/dev_v74/safestep_start.sh` (stop: `~/safestep/dev_v74/safestep_stop.sh --all`) |
| Restore v7.5 from the laptop backup | on the laptop, in `csa0312 lazy`: `scp safestep-backups/safestep-proto_v75-20261113-1340-handover.tgz athisayacherub@192.168.55.1:/tmp/` then on the Jetson: `~/safestep/proto_v75/stop.sh; cd ~/safestep && mv proto_v75 proto_v75.old_$(date +%Y%m%d-%H%M%S) && tar xzf /tmp/safestep-proto_v75-20261113-1340-handover.tgz proto_v75` (the voice cache is rebuilt by itself in about 2 minutes; espeak until then) |

No system settings, firmware, packages or autostart were changed. Runtime actions outside the folder:
`bluetoothctl connect 50:5E:5C:19:C3:E1` and `pactl set-default-sink` when WILLEN drops and returns,
`pactl set-sink-volume ... 80%` at start-up and after reconnection, RTS resets of the ESP32 (never the bootloader).

## Checks
| What | Command |
|---|---|
| v7.5 checks (simulated, silent) | `cd ~/safestep/proto_v75/tests && python3 test_v75.py` (32 checks) |
| Existing suites on v7.5 | `cd ~/safestep/proto_v75/tests && for t in test_speaker test_degraded test_health test_sensors test_filter test_naming test_repeats test_floor; do python3 $t.py | tail -1; done` |
| One announced listening check | `python3 ~/safestep/proto_v75/tests/audio_ab.py --voice piper --keepalive on --confirm-volume 80` (plays "Obstacle ahead" once; refuses if the volume differs) |
