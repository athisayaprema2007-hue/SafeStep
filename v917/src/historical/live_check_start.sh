#!/bin/bash
# SafeStep v7.6c DEV (NOT VALIDATED): start the dev demo for a supervised live check, voice MUTED,
# lossless frames + decision log. Stops v7.5 first. No supervisor/watchdog: for checks with the owner present only.
# Stop with ./live_check_stop.sh (it restarts v7.5 muted).
#
#   live_check_start.sh            the live check (records about 1 GB/min)
#   live_check_start.sh --check [S] SILENT launch check: same programs and flags but NO recording, voice muted
#                                  (muted plays nothing, keep-alive off); runs S seconds (default 40), reports the
#                                  version and the module files actually loaded, then restarts v7.5 muted.
set -u
D=~/safestep/dev_v76
CHECK=0; SECS=40
if [ "${1:-}" = "--check" ]; then CHECK=1; SECS=${2:-40}; fi
DEMO_FLAGS=(--floor --sensors --audio-prefer bluez --bt-device 50:5E:5C:19:C3:E1 --sink-volume 80 --start-muted)
REC_FLAGS=(--record --record-lossless --decision-log --label-log)
export DISPLAY=:1 XAUTHORITY=/run/user/$(id -u)/gdm/Xauthority XDG_RUNTIME_DIR=/run/user/$(id -u)
~/safestep/proto_v75/stop.sh --quiet
pkill -TERM -f 'dev_v76/[d]etect_demo.py' 2>/dev/null; pkill -TERM -f 'dev_v76/esp32/[s]ensor_feed.py' 2>/dev/null
sleep 1
if [ "$CHECK" = 0 ]; then
  free_gb=$(df --output=avail -BG ~ | tail -1 | tr -dc 0-9)
  [ "$free_gb" -lt 40 ] && { echo "only ${free_gb} GB free (lossless needs about 1 GB/min); not starting"; ~/safestep/proto_v75/start.sh --start-muted; exit 1; }
  O=~/safestep/logs/v76c_live_$(date +%Y%m%d-%H%M%S)
else
  O=~/safestep/logs/v76c_launchcheck_$(date +%Y%m%d-%H%M%S)
fi
mkdir -p "$O"; [ "$CHECK" = 0 ] && ln -sfn "$O" ~/safestep/logs/v76c_live_latest
setsid nohup python3 -u $D/esp32/sensor_feed.py --print-every 30 > "$O/sensor_feed.log" 2>&1 < /dev/null &
cd $D
if [ "$CHECK" = 0 ]; then
  setsid nohup python3 -u $D/detect_demo.py "${DEMO_FLAGS[@]}" "${REC_FLAGS[@]}" > "$O/demo.log" 2>&1 < /dev/null &
  echo "v7.6c DEV started (muted); logs in $O"
  exit 0
fi
# --- silent launch check ---
setsid nohup python3 -u $D/tools/module_probe.py "$O/modules.json" $D/detect_demo.py "${DEMO_FLAGS[@]}" \
  > "$O/demo.log" 2>&1 < /dev/null &
echo "launch check: running ${SECS} s (muted, no recording); logs in $O"
sleep "$SECS"
python3 - "$O" <<'EOF'
import hashlib, json, os, re, sys
O = sys.argv[1]
H = lambda p: hashlib.md5(open(p, "rb").read()).hexdigest()[:8]
log = open(os.path.join(O, "demo.log"), errors="replace").read()
m = json.load(open(os.path.join(O, "modules.json")))
print("script     :", m["script"], H(m["script"]))
print("sys.path[0]:", m["sys_path0"])
v = re.search(r"SafeStep v[0-9.]+[a-z]?[^\n]*", log)
print("version    :", v.group(0)[:110] if v else "NOT FOUND")
bad = 0
for name, f in sorted(m["modules"].items()):
    if "/safestep/" not in f:
        continue
    where = "dev_v76" if "/dev_v76/" in f else ("SHARED" if re.search(r"/safestep/(floor|models|config)/", f) else "OTHER")
    bad += where == "OTHER"
    print(f"module     : {name:22s} {where:7s} {H(f)} {f}")
for k in ("STARTUP", "voice:", "keep-alive", "sink volume", "fps="):
    for line in [l for l in log.splitlines() if k in l][:2]:
        print("log        :", line[:140])
print("feed       :", " | ".join(open(os.path.join(O, "sensor_feed.log"), errors="replace").read().splitlines()[:4])[:300])
feed = open(os.path.join(O, "sensor_feed.log"), errors="replace").read()
ok = {"version v7.6c": bool(v and "v7.6c" in v.group(0)),
      "script is dev_v76/detect_demo.py": m["script"].endswith("dev_v76/detect_demo.py"),
      "launched from dev_v76": m["sys_path0"].endswith("dev_v76"),
      "voice_cache from dev_v76": m["modules"].get("voice_cache", "").endswith("dev_v76/voice_cache.py"),
      "no module from another version": not bad,
      "voice muted": "STARTUP OK   voice: muted" in log,
      "feed did not open ttyACM": "ttyACM" not in feed}
for k, val in ok.items():
    print("check      :", "PASS" if val else "FAIL", k)
print("RESULT     :", "OK" if all(ok.values()) else "CHECK FAILED")
EOF
pkill -TERM -f 'dev_v76/[d]etect_demo.py'; pkill -TERM -f 'dev_v76/esp32/[s]ensor_feed.py'
for i in $(seq 1 20); do pgrep -f 'dev_v76/[d]etect_demo.py' >/dev/null || break; sleep 0.5; done
pkill -KILL -f 'dev_v76/[d]etect_demo.py' 2>/dev/null
~/safestep/proto_v75/start.sh --start-muted | tail -2
