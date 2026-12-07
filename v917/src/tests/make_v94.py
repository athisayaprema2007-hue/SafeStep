#!/usr/bin/env python3
"""Build dev_v94 from dev_v93 (read only): the three findings of the independent review of v9.3 (2026-11-15).
No feature, no detection threshold. Area suppression stays OFF; new-layer speech stays opt-in. Rebuildable.

E entry points  start.sh / stop.sh take the build from THEIR OWN location. start.sh --check prints the build, the
                exact supervisor and demo commands and the file hashes, and starts / stops NOTHING. stop.sh signals
                only processes of this build. supervisor.py --dry-run prints the component commands and creates no
                lock, log or state file. The replay tool and the saved-frame harness default to this build.
                Everything inherited that targets another build (old live-check scripts, the RC's autostart files,
                old helper tools, cross-version tests, old checksum lists and documents) is moved to historical/.
P playback      ONE routine (_watch) for the primary player and the old-voice fallback: bounded (stuck player
                stopped at the limit), interruptible (mute, obstacle gone, waiting warning after the protected part),
                one terminal status, and no player left running.
C coverage      a revoked existing warning also clears coverage held by identities in the revival cache and the
                'restore to' copies kept for undelivered / unspoken warnings. Reports carry the ATTEMPT number of the
                existing filter's alert; a report about another attempt is ignored by both layers."""
import os
import re
import shutil
import stat

D = os.path.expanduser("~/safestep/dev_v94")
SRC = os.path.expanduser("~/safestep/dev_v93")
OWN = os.path.basename(D)
for _f in ("detect_demo.py", "hazard_layer.py", "supervisor.py", "voice_cache.py"):
    shutil.copyfile(os.path.join(SRC, _f), os.path.join(D, _f))
for _f in sorted(os.listdir(os.path.join(SRC, "tests"))):
    if (_f.startswith("test_") and _f.endswith(".py")) or _f in ("_buildroot.py", "depth_replay.py", "main_harness.py"):
        if os.path.exists(os.path.join(D, "historical", "tests", _f)):
            continue                                   # already set aside by an earlier run of this script
        shutil.copyfile(os.path.join(SRC, "tests", _f), os.path.join(D, "tests", _f))
shutil.copyfile(os.path.join(SRC, "tests", "run_tests_v92.sh"), os.path.join(D, "tests", "run_tests.sh"))


def edit(path, old, new, count=1):
    p = os.path.join(D, path)
    s = open(p).read()
    n = s.count(old)
    assert n == count, f"{path}: anchor found {n} times, expected {count}:\n{old[:160]}"
    open(p, "w").write(s.replace(old, new))


def cut(path, start, end, new):
    """Replace everything from `start` up to and including `end` (each must occur exactly once, in order)."""
    p = os.path.join(D, path)
    s = open(p).read()
    assert s.count(start) == 1 and s.count(end) >= 1, f"{path}: slice markers not unique: {start[:60]!r} / {end[:60]!r}"
    i = s.index(start)
    j = s.index(end, i) + len(end)
    open(p, "w").write(s[:i] + new + s[j:])


# =================================================================== P: one playback routine
edit("detect_demo.py", 'VERSION_LABEL = ("SafeStep v9.3 DEV (v9.2 + delivery fixes R1-R3;',
     'VERSION_LABEL = ("SafeStep v9.4 DEV (v9.3 + entry points, bounded fallback, cache revocation; delivery fixes R1-R3;')
cut("detect_demo.py", '''            invalid_since = None
            stuck = False
            while self.proc.poll() is None:''', '''            self._result(seq_id, status)
''', '''            status = self._watch(text, priority, still_valid, protect_s, protect_eff, t_start, cancels0)
            if (status.startswith("failed:exit") and from_file and priority >= PRIO_WARNING and self.running
                    and not self.muted):
                # the voice FILE could not be played: the warning is said in the old voice, once, and that playback
                # runs under exactly the same rules as the first (v9.4 P: it used to have its own unbounded loop)
                proc2, err2 = self._launch(self.build_cmd(spoken, priority))
                if proc2 is None:
                    status = "failed:launch"
                else:
                    print(f"{ts()} FALLBACK: \\"{spoken}\\" repeated in the OLD voice after the file player failed", flush=True)
                    self.log.append(("old_voice", text))
                    self.old_voice_used = getattr(self, "old_voice_used", 0) + 1
                    cancels0 = self.cancels
                    with self.lock:
                        self.proc = proc2
                        self.current_start, self.current_protect = time.monotonic(), protect_eff
                        self.current_prio = priority
                    status = self._watch(text, priority, still_valid, protect_s, protect_eff, self.current_start, cancels0)
            self._result(seq_id, status)
''')
edit("detect_demo.py", '''    def build_cmd(self, text, priority):''', '''    def _watch(self, text, priority, still_valid, protect_s, protect_eff, t_start, cancels0):
        """v9.4 P: ONE playback routine, used for the primary player and for the old-voice fallback.
        Bounded: a player still running at the limit is stopped and reported failed. Interruptible: mute, an obstacle
        that has gone, a waiting warning after the protected part. Leaves no player running.
        -> "completed" | "cut:<played>:<needed>" (ended BY the Speaker) | "failed:<why>"."""
        proc = self.proc
        invalid_since, stuck = None, False
        while proc.poll() is None:
            if self.muted or not self.running:
                break
            played = time.monotonic() - t_start
            if played > (self.max_warn_play_s if priority >= PRIO_WARNING else self.max_play_s):
                stuck = True
                break
            if not still_valid():
                invalid_since = invalid_since or time.monotonic()
                if time.monotonic() - invalid_since > 0.6 and played >= protect_eff:
                    self._cancel_current()
                    self.cut_short += 1
                    self.last_text = f"{text} (cut short)"
                    self.log.append(("cut", text))
                    print(f"{ts()} speech cut short after {played:.2f} s (no longer valid): {text}", flush=True)
                    break
            else:
                invalid_since = None
            if protect_s and played >= protect_eff:
                # protection over: an equal-priority warning that waited for it may now take over
                with self.cv:
                    waiting = [it for it in self.items if it[0] >= priority and it[5] > 0
                               and time.monotonic() - it[1] <= self.max_age and it[4]()]
                if waiting:
                    self._cancel_current()
                    self.replaced += 1
                    self.log.append(("replaced", text))
                    print(f"{ts()} speech ended after its protected {played:.2f} s for a waiting warning: "
                          f"{text}", flush=True)
                    break
            time.sleep(0.05)
        played = time.monotonic() - t_start
        rc = proc.poll()
        ended_by_us = self.cancels != cancels0 or self.muted or not self.running
        if proc.poll() is None:                           # never leave a player behind
            try:
                proc.terminate()
                proc.wait(timeout=0.5)
            except Exception:  # noqa: BLE001
                try:
                    proc.kill()
                    proc.wait(timeout=0.5)
                except Exception:  # noqa: BLE001
                    pass
        if stuck:
            self.player_failures += 1
            self.log.append(("player_stuck", text))
            print(f"{ts()} SPEECH FAILED: player still running after {played:.1f} s for \\"{text}\\": stopped", flush=True)
            return f"failed:stuck:{played:.2f}"
        if rc == 0:
            return "completed"
        if ended_by_us or rc is None:
            return f"cut:{played:.2f}:{protect_eff:.2f}"
        self.player_failures += 1
        self.log.append(("player_failed", text))
        print(f"{ts()} SPEECH FAILED: player exited with status {rc} after {played:.2f} s for \\"{text}\\"", flush=True)
        return f"failed:exit{rc}:{played:.2f}"

    def build_cmd(self, text, priority):''')

# =================================================================== C: existing filter attempts
edit("detect_demo.py", '''        undo = {"t": t, "t_last": t.last_alert, "f_last": self.last_alert, "al": self.alert_last.get(t.id), "now": now}''',
     '''        self._attempt = getattr(self, "_attempt", 0) + 1     # v9.4 C: every alert is one numbered delivery attempt
        undo = {"t": t, "t_last": t.last_alert, "f_last": self.last_alert, "al": self.alert_last.get(t.id), "now": now,
                "attempt": self._attempt}''')
edit("detect_demo.py", '''    def delivery(self, tid, status, now, min_s=1.0):
        """Speech report for the alert of track `tid`. -> 'started' | 'delivered' | 'unspoken' | 'undone' | None."""
        u = getattr(self, "_deliv", {}).get(tid)
        if u is None:
            return None''', '''    def attempt_of(self, tid):
        """v9.4 C: the number of the current delivery attempt for track `tid` (None if none is open)."""
        return getattr(self, "_deliv", {}).get(tid, {}).get("attempt")

    def delivery(self, tid, status, now, min_s=1.0, attempt=None):
        """Speech report for the alert of track `tid`. -> 'started' | 'delivered' | 'unspoken' | 'undone' | None.
        v9.4 C: a report naming another attempt than the open one is ignored (None)."""
        u = getattr(self, "_deliv", {}).get(tid)
        if u is None or (attempt is not None and u.get("attempt") != attempt):
            return None''')
edit("detect_demo.py", '''            alert_acks.append((o_tid, "failed:no-report"))''',
     '''            alert_acks.append((o_tid, flt.attempt_of(o_tid), "failed:no-report"))''')
edit("detect_demo.py", '''            a_tid, a_st = alert_acks.popleft()
            a_res = flt.delivery(a_tid, a_st, mono)
            if hz is not None and a_res in ("undone", "unspoken", "delivered"):
                hz.baseline_delivery(a_tid, a_res, mono)                    # v9.3 R3: same attempt, both layers''',
     '''            a_tid, a_att, a_st = alert_acks.popleft()
            a_res = flt.delivery(a_tid, a_st, mono, attempt=a_att)
            if hz is not None and a_res in ("undone", "unspoken", "delivered"):
                hz.baseline_delivery(a_tid, a_res, mono, attempt=a_att)     # v9.4 C: the SAME attempt in both layers''')
edit("detect_demo.py", '''                        on_result=lambda st, tid=alert.id: alert_acks.append((tid, st)))          # v9.2 D1''',
     '''                        on_result=lambda st, tid=alert.id, att=flt.attempt_of(alert.id):
                        alert_acks.append((tid, att, st)))                                         # v9.2 D1, v9.4 C''')
edit("detect_demo.py", '''                                    None if not alert else {"id": alert.id, "label": LABELS[alert.cls],
                                                            "box": [int(v) for v in alert.box]},''',
     '''                                    None if not alert else {"id": alert.id, "label": LABELS[alert.cls],
                                                            "box": [int(v) for v in alert.box],
                                                            "attempt": flt.attempt_of(alert.id)},''')

# =================================================================== C: hazard layer
edit("hazard_layer.py", '''        self.revoked_bids = {}            # v9.3 R3: existing-filter track id -> time its coverage was revoked''',
     '''        self.revoked_bids = {}            # v9.3 R3: existing-filter track id -> time its coverage was revoked
        self.bid_attempt = {}             # v9.4 C: existing-filter track id -> number of its latest alert attempt''')
edit("hazard_layer.py", '''                    t.cover_bid = alert["id"]                # v9.3 R3: WHICH existing warning justifies this''',
     '''                    t.cover_bid = alert["id"]                # v9.3 R3: WHICH existing warning justifies this
                    t.cover_attempt = alert.get("attempt")   # v9.4 C: ... and which delivery attempt''')
edit("hazard_layer.py", '''            self.recent_alerts.append((now, list(alert["box"]), alert.get("label"), alert["id"]))
            self.revoked_bids.pop(alert["id"], None)         # a NEW attempt for that track''',
     '''            self.recent_alerts.append((now, list(alert["box"]), alert.get("label"), alert["id"], alert.get("attempt")))
            self.revoked_bids.pop(alert["id"], None)         # a NEW attempt for that track
            self.bid_attempt[alert["id"]] = alert.get("attempt")''')
edit("hazard_layer.py", '''                t.warned = (now, t.z_now(), "baseline earlier")
                t.cover_bid = t.link''', '''                t.warned = (now, t.z_now(), "baseline earlier")
                t.cover_bid = t.link
                t.cover_attempt = self.bid_attempt.get(t.link)''')
edit("hazard_layer.py", '''                t.cover_bid = dup[0][3] if len(dup[0]) > 3 else None''',
     '''                t.cover_bid = dup[0][3] if len(dup[0]) > 3 else None
                t.cover_attempt = dup[0][4] if len(dup[0]) > 4 else None''')
edit("hazard_layer.py", '''        t.warned, t.cover_bid = None, None
        t.defer_since = None              # the existing filter gets its 1.5 s to retry first (no double warning)''',
     '''        t.warned, t.cover_bid, t.cover_attempt = None, None, None
        t.defer_since = None              # the existing filter gets its 1.5 s to retry first (no double warning)''')
edit("hazard_layer.py", '''        before = t.warned
        t.warned_before = before''', '''        before = t.warned
        t.warned_before = before
        # v9.4 C: if what would be restored is a coverage inherited from the existing filter, remember from which alert
        t.before_bid = getattr(t, "cover_bid", None) if (before is not None and "baseline" in str(before[2])) else None''')
edit("hazard_layer.py", '''            self.pending[t.id] = {"before": before, "t": now, "region": region, "box": list(d["box"]),''',
     '''            self.pending[t.id] = {"before": before, "before_bid": t.before_bid, "t": now, "region": region, "box": list(d["box"]),''')
cut("hazard_layer.py", '''    def baseline_delivery(self, bid, result, now):''', '''        for k in [k for k, v in self.revoked_bids.items() if now - v > 60.0]:
            del self.revoked_bids[k]
''', '''    def baseline_delivery(self, bid, result, now, attempt=None):
        """Main loop: what became of the existing filter's warning for its track `bid` (delivery attempt `attempt`).
        'undone'    not delivered -> every coverage inherited from that attempt is revoked
        'unspoken'  the voice was off -> the coverage is marked unspoken (evaluated again when the voice returns)
        'delivered' playback completed -> the coverage stands
        v9.4 C: applies to live identities AND to those waiting in the revival cache, and to the 'restore to' copies
        kept for undelivered / unspoken warnings. A report about an older attempt than the current one is ignored."""
        cur = self.bid_attempt.get(bid)
        if attempt is not None and cur is not None and attempt != cur:
            self._write({"kind": "coverage_report_ignored", "baseline_id": bid, "attempt": attempt, "current": cur,
                         "result": result}, now)
            return
        everyone = list(self.tracks) + [dd[0] for dd in self.dead]
        mine = [t for t in everyone if getattr(t, "cover_bid", None) == bid and t.warned is not None
                and (attempt is None or getattr(t, "cover_attempt", None) in (None, attempt))]
        if result == "undone":
            self.revoked_bids[bid] = now
            self.recent_alerts = [a for a in self.recent_alerts if not (len(a) > 3 and a[3] == bid)]
            for t in mine:
                self._revoke(t, now, "existing warning for track #%s was not delivered%s"
                             % (bid, "" if t in self.tracks else " (identity was in the revival cache)"))
            for t in everyone:                           # copies that could RESTORE that coverage later
                if getattr(t, "before_bid", None) == bid:
                    t.warned_before, t.before_bid = None, None
            for pend in self.pending.values():
                if pend.get("before_bid") == bid:
                    pend["before"], pend["before_bid"] = None, None
        elif result == "unspoken" and self.require_ack:
            for t in mine:
                t.warned_before, t.before_bid = None, None
                t.warned = (t.warned[0], t.warned[1], "unspoken:baseline")
            self._write({"kind": "coverage_unspoken", "baseline_id": bid, "tracks": [t.id for t in mine]}, now)
        elif result == "delivered":
            self._write({"kind": "coverage_confirmed", "baseline_id": bid, "tracks": [t.id for t in mine]}, now)
        for k in [k for k, v in self.revoked_bids.items() if now - v > 60.0]:
            del self.revoked_bids[k]
''')
print("dev_v94: playback and coverage fixes applied")

# =================================================================== E: supervisor dry run
edit("supervisor.py", '''    ap.add_argument("--lock", default="/tmp/safestep/supervisor.lock")''',
     '''    ap.add_argument("--lock", default="/tmp/safestep/supervisor.lock")
    ap.add_argument("--dry-run", action="store_true",
                    help="v9.4: print the component commands of THIS build and exit. Starts nothing; creates no lock, "
                         "log or state file")''')
p = os.path.join(D, "supervisor.py")
s = open(p).read()
a0 = "    os.makedirs(os.path.dirname(a.lock), exist_ok=True)\n"
a1 = '''    log(f"SafeStep v7.8 DEV supervisor{' (depth on)' if a.depth else ''}, logs in {a.log_dir}")\n'''
assert s.count(a0) == 1 and s.count(a1) == 1
i, j = s.index(a0), s.index(a1) + len(a1)
block = s[i:j].replace("SafeStep v7.8 DEV supervisor", "SafeStep supervisor of {os.path.basename(HERE)}")
block = "    if not a.dry_run:\n" + "".join(("    " + ln if ln.strip() else ln) for ln in block.splitlines(True))
s = s[:i] + block + s[j:]
old = '''    demo = Component("demo", demo_cmd, a.log_dir, heartbeat=a.heartbeat)
    comps.append(demo)
'''
assert s.count(old) == 1
s = s.replace(old, old + '''    if a.dry_run:                                    # v9.4 E: say what WOULD run; start nothing
        print(f"DRY RUN supervisor of {HERE}: nothing started, no lock / log / state file created")
        for c in comps:
            extra = ["--start-muted"] if (c is demo and a.start_muted) else []
            print(f"COMPONENT {c.name}: {' '.join(c.base_cmd + extra)}")
        sys.exit(0)
''')
open(p, "w").write(s)

# =================================================================== E: replay tool and harness take THIS build
edit("tests/depth_replay.py", '''ap.add_argument("--module", default=os.path.expanduser("~/safestep/dev_v91/detect_demo.py"))''',
     '''ap.add_argument("--module", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "detect_demo.py"),
                help="v9.4: defaults to the build this tool sits in (provenance.json records what was loaded)")''')
edit("tests/main_harness.py", '''RC = os.path.expanduser("~/safestep/rc_v90")''',
     '''RC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # v9.4: the build this harness sits in''')

# =================================================================== E: start.sh / stop.sh
START = r'''#!/bin/bash
# SafeStep __OWN__ (NOT VALIDATED): start THIS build under its own supervisor. The build is the folder this script
# is in; nothing here names another build.
#   start.sh --check [options]   print the build, the exact commands and the file hashes. STARTS AND STOPS NOTHING.
#   start.sh [--start-muted] [--no-depth] [--no-buddy] [--no-sensors] [--snapshots DIR] [--hazard-speak]
# Images are saved only with --snapshots DIR (or --check-log). New-layer speech only with --hazard-speak.
# Starting stops any other SafeStep build first (it would hold the camera); what was stopped is listed.
set -u
P=$(dirname "$(realpath "${BASH_SOURCE[0]}")")
CHECK=0; DEPTH=--depth; ARGS=()
for a in "$@"; do
  case "$a" in --check) CHECK=1 ;; --no-depth) DEPTH= ;; *) ARGS+=("$a") ;; esac
done
if [ "$CHECK" = 1 ]; then
  echo "BUILD $P"
  for f in supervisor.py detect_demo.py hazard_layer.py voice_cache.py obstacle_proposals.py; do
    echo "sha256 $(sha256sum "$P/$f" | cut -c1-64)  $f"
  done
  echo "SUPERVISOR COMMAND python3 -u $P/supervisor.py --log-dir <new log folder> $DEPTH ${ARGS[*]}"
  echo "DEMO COMMAND (from supervisor.py --dry-run):"
  python3 "$P/supervisor.py" --dry-run $DEPTH "${ARGS[@]}" 2>&1 | sed 's/^/  /'
  echo "OTHER SAFESTEP PROCESSES RUNNING NOW (a real start would stop these): $(pgrep -af 'safestep/[^ /]+/(supervisor|detect_demo)\.py' | grep -v pgrep | grep -vc "^$" )"
  echo "NOTHING STARTED, NOTHING STOPPED (launch check only; the camera was not opened)"
  exit 0
fi
export DISPLAY=:1 XAUTHORITY=/run/user/$(id -u)/gdm/Xauthority XDG_RUNTIME_DIR=/run/user/$(id -u)
# stop every other SafeStep process, whatever build it belongs to (pattern on the process, not a list of builds)
for pid in $(pgrep -f "$HOME/safestep/([^ /]+/)?(supervisor|detect_demo|buddy/buddy|esp32/sensor_feed)\.py"); do
  cmd=$(tr '\0' ' ' < /proc/$pid/cmdline 2>/dev/null)
  case "$cmd" in *"$P/"*) ;; *) echo "stopping other SafeStep process $pid: ${cmd:0:90}"; kill -TERM "$pid" 2>/dev/null ;; esac
done
"$P/stop.sh" --quiet
sleep 1
mkdir -p /tmp/safestep
L=$HOME/safestep/logs/__TAG___$(date +%Y%m%d-%H%M%S)
mkdir -p "$L"
setsid nohup python3 -u "$P/supervisor.py" --log-dir "$L" $DEPTH "${ARGS[@]}" > "$L/supervisor.log" 2>&1 < /dev/null &
echo "$(basename "$P") supervisor: started (pid $!); logs in $L"
for i in $(seq 1 40); do sleep 1; grep -q "STARTUP" "$L/demo.log" 2>/dev/null && break; done
sleep 2
grep -E "STARTUP|VERSION|image saving|depth:" "$L/demo.log" 2>/dev/null | tail -12
echo "processes of this build: $(pgrep -fc "$P/(detect_demo|buddy/buddy|esp32/sensor_feed|supervisor)\.py")"
'''
STOP = r'''#!/bin/bash
# Stop THIS build (the folder this script is in): its supervisor and everything it started. Signals nothing else.
#   stop.sh [--quiet] [--restore-v75]     --restore-v75: afterwards start the stable v7.5 prototype, voice MUTED
Q=0; R=0
for a in "$@"; do [ "$a" = "--quiet" ] && Q=1; [ "$a" = "--restore-v75" ] && R=1; done
say() { [ "$Q" = 1 ] || echo "$@"; }
P=$(dirname "$(realpath "${BASH_SOURCE[0]}")")
mine() { pgrep -f "$P/$1"; }
for pid in $(mine 'supervisor\.py'); do kill -TERM "$pid" 2>/dev/null; done
for i in $(seq 1 30); do [ -z "$(mine 'supervisor\.py')" ] && break; sleep 0.5; done
for pat in 'detect_demo\.py' 'buddy/buddy\.py' 'esp32/sensor_feed\.py' 'supervisor\.py'; do
  pids=$(mine "$pat"); [ -z "$pids" ] && continue
  kill -TERM $pids 2>/dev/null; sleep 2
  pids=$(mine "$pat"); [ -n "$pids" ] && kill -KILL $pids 2>/dev/null
done
say "$(basename "$P") stopped (processes of this build left: $(pgrep -fc "$P/(detect_demo|buddy/buddy|esp32/sensor_feed|supervisor)\.py"))"
[ "$R" = 1 ] && "$HOME/safestep/proto_v75/start.sh" --start-muted   # RESTORE: the one documented rollback target
exit 0
'''
for name, body in (("start.sh", START), ("stop.sh", STOP)):
    fp = os.path.join(D, name)
    open(fp, "w").write(body.replace("__OWN__", OWN).replace("__TAG__", OWN.replace("dev_", "")))
    os.chmod(fp, os.stat(fp).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

# =================================================================== E: set aside everything inherited
H = os.path.join(D, "historical")
os.makedirs(os.path.join(H, "tests"), exist_ok=True)
os.makedirs(os.path.join(H, "docs"), exist_ok=True)
OTHER = re.compile(r"safestep/((?:dev_v\d+|rc_v\d+|proto_v\d+))\b")
moved = []


def aside(rel, sub=""):
    src_p = os.path.join(D, rel)
    if not os.path.exists(src_p):
        return
    dst = os.path.join(H, sub, os.path.basename(rel))
    if os.path.exists(dst):
        shutil.rmtree(dst) if os.path.isdir(dst) else os.remove(dst)
    shutil.move(src_p, dst)
    if os.path.isfile(dst):
        os.chmod(dst, os.stat(dst).st_mode & ~(stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH))    # not executable
    moved.append(rel)


for rel in ("live_check_start.sh", "live_check_start.sh.bak_2320", "live_check_stop.sh", "start_v75_copy.sh.txt",
            "stop_v75_copy.sh.txt", "autostart", "esp32/apply_port_fix_v75.sh"):
    aside(rel)
for rel in ("COMMANDS.md", "DEV_V76B.md", "PROPOSALS_V79.md", "PROTOTYPE_V75.md", "RC_V90_HANDOVER.md", "V91_BUDDY_BUILD.md",
            "README_V92_REVIEW.md", "README_V93_REVIEW.md", "DEPENDENCIES_RC90.txt", "SHA256SUMS_rc90.txt", "SHA256SUMS.txt",
            "SHA256SUMS_v77.txt", "SHA256SUMS_v78.txt", "SHA256SUMS_v79.txt", "SHA256SUMS_v91.txt", "SHA256SUMS_v92.txt",
            "SHA256SUMS_v93.txt"):
    aside(rel, "docs")
T = os.path.join(D, "tests")
KEEP = {"depth_replay.py", "main_harness.py", "_buildroot.py", "run_tests.sh"}
for f in sorted(os.listdir(T)):
    fp = os.path.join(T, f)
    if not os.path.isfile(fp) or f in KEEP or re.match(r"make_v\d+\.py$", f):
        continue
    if f in ("test_v76.py", "test_ports.py", "test_regress_v80.py", "run_tests_v92.sh", "run_v93_after.sh", "run_v93_all.sh"):
        aside(os.path.join("tests", f), "tests")
        continue
    if f.startswith("test_") and f.endswith(".py"):
        continue                                        # this build's tests (routed by _buildroot)
    if f.endswith((".py", ".sh")):
        code = "\n".join(l for l in open(fp, errors="replace").read().splitlines() if not l.lstrip().startswith("#"))
        if [m for m in OTHER.findall(code) if m != OWN]:
            aside(os.path.join("tests", f), "tests")
open(os.path.join(H, "README.txt"), "w").write(f"""historical/ - NOT PART OF {OWN}

Everything in this folder was inherited from earlier SafeStep versions when the build folder was copied. These files
name or start OTHER builds (v7.5, v7.6, v7.7, v7.8, v7.9, the v9.0 RC, v9.1 ...). They are kept for the record only,
are not executable here, and must not be used as this build's launchers, live checks, autostart or tools.

 - live_check_*.sh         v7.6c live check: starts dev_v76 and RECORDS frames in its normal mode
 - autostart/              the v9.0 RC's systemd unit and installer (they start rc_v90, not this build)
 - *_v75_copy.sh.txt, esp32/apply_port_fix_v75.sh   helpers that act on the v7.5 prototype
 - tests/                  cross-version comparisons and tools with other builds' paths built in
 - docs/                   documents and checksum lists of earlier versions

This build's entry points are: start.sh, stop.sh, supervisor.py, detect_demo.py, tests/run_tests.sh,
tests/depth_replay.py, tests/main_harness.py.  There is no autostart for this build.
""")
print(f"dev_v94: {len(moved)} inherited files / folders set aside in historical/")

# =================================================================== tests and runner
def tedit(fn, old, new):
    p = os.path.join(T, fn)
    s = open(p).read()
    assert s.count(old) == 1, f"{fn}: anchor found {s.count(old)} times:\n{old[:120]}"
    open(p, "w").write(s.replace(old, new))


# test_rc_integration 5c read the RC's autostart file from the build root. That file is the RC's, now under
# historical/. The assertion is unchanged (muted, no --hazard-speak); only the path follows the file.
tedit("test_rc_integration.py", '''env = open(os.path.join(RC, "autostart", "autostart_rc90.env")).read()''',
      '''env = open(os.path.join(RC, "historical", "autostart", "autostart_rc90.env")).read()   # v9.4: the RC's file, set aside''')
p = os.path.join(T, "run_tests.sh")
s = open(p).read()
s = s.replace('OUT=${2:-$HOME/safestep/checks/audit_v93/after}', 'OUT=${2:-$HOME/safestep/checks/audit_v94/after}')
s = s.replace('HIST="test_v76.py test_ports.py test_regress_v80.py"     # cross-version / historical on purpose: not run here',
              'HIST=""     # v9.4: the cross-version tests live in historical/tests and are not part of this build')
open(p, "w").write(s)
os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)
print("dev_v94: entry points, historical/ and runner done")
