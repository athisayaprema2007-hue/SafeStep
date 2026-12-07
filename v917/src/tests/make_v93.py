#!/usr/bin/env python3
"""Build dev_v93 from dev_v92 (read only): the three delivery defects of the independent follow-up review of
2026-11-15, plus the runner's exit status and provenance in every test log. No feature, no detection threshold.
Area suppression stays OFF; new-layer speech stays opt-in. Rebuildable: always starts from dev_v92's files.

R1 launch     a player that cannot be launched no longer kills the speech worker. The item is reported
              "failed:launch"; for a warning whose FILE player cannot start, the old voice is tried first. Any other
              error inside one item is caught, reported "failed:worker-error", and the worker carries on.
              A pending warning with no report for 15 s is treated as failed (hazard layer and existing filter).
R2 failure    a non-zero player exit is "failed:exit<rc>" unless the Speaker itself cancelled the playback (then
              "cut:<played>:<needed>"). Failed is never delivered. A cut counts as played only if the PROTECTED part
              of the phrase was played (needed = protect_s, + 0.7 s when the "Warning," lead-in is spoken; the
              protection itself is extended by the same 0.7 s so a replacement cannot cut the lead-in phrase early).
              Cached audio is validated as a WAV (header, frames) before use; invalid -> substitute / old voice for
              warnings. A file player that fails while playing a warning -> the warning is spoken in the old voice.
R3 coverage   the hazard layer records WHICH existing-filter track justified an inherited coverage. It is revoked
              when that track is no longer alerted, or when the main loop reports that warning as not delivered;
              marked unspoken when the voice was off. A revoked track is not re-covered until a new alert.
R4 tooling    run_tests exits non-zero if any test failed, loaded another build, or printed no provenance;
              _buildroot prints provenance at exit for every test that imports it; all tests import it.
Words: "delivered" in code and logs means PLAYBACK COMPLETED (or its protected part). It never means heard."""
import os
import re
import shutil

D = os.path.expanduser("~/safestep/dev_v93")
SRC = os.path.expanduser("~/safestep/dev_v92")
for _f in ("detect_demo.py", "hazard_layer.py", "supervisor.py", "voice_cache.py"):
    shutil.copyfile(os.path.join(SRC, _f), os.path.join(D, _f))
for _f in sorted(os.listdir(os.path.join(SRC, "tests"))):
    if (_f.startswith("test_") and _f.endswith(".py")) or _f in ("_buildroot.py", "run_tests_v92.sh"):
        shutil.copyfile(os.path.join(SRC, "tests", _f), os.path.join(D, "tests", _f))


def edit(path, old, new, count=1):
    p = os.path.join(D, path)
    s = open(p).read()
    n = s.count(old)
    assert n == count, f"{path}: anchor found {n} times, expected {count}:\n{old[:160]}"
    open(p, "w").write(s.replace(old, new))


# =================================================================== detect_demo.py : Speaker
edit("detect_demo.py", 'VERSION_LABEL = ("SafeStep v9.2 DEV (v9.1 + audit fixes F1-F7;',
     'VERSION_LABEL = ("SafeStep v9.3 DEV (v9.2 + delivery fixes R1-R3; audit fixes F1-F7;')
edit("detect_demo.py", '''import time

import cv2''', '''import time
import wave

import cv2''')
edit("detect_demo.py", '''        self.results = {}                            # v9.2 F5: seq -> callback(status) for delivery reports
''', '''        self.results = {}                            # v9.2 F5: seq -> callback(status) for delivery reports
        # v9.3: use_files None = play voice FILES only with the real voice (as before); file_cmd = the file player
        self.use_files, self.file_cmd = None, (lambda path: ["paplay", path])
        self.cancels = 0                             # v9.3 R2: playbacks cancelled BY the Speaker (intentional)
        self.launch_failures = self.player_failures = 0
        self._wav_checked, self._cur_seq = {}, None
        # v9.3 R1: a player that never exits must not block the worker (limits far above any real phrase length)
        self.max_warn_play_s, self.max_play_s = 12.0, 60.0
''')
edit("detect_demo.py", '''            invalid_since = None
            while self.proc.poll() is None:
                if self.muted:
                    break
                played = time.monotonic() - t_start''', '''            invalid_since = None
            stuck = False
            while self.proc.poll() is None:
                if self.muted:
                    break
                played = time.monotonic() - t_start
                if played > (self.max_warn_play_s if priority >= PRIO_WARNING else self.max_play_s):
                    stuck = True                             # v9.3 R1: the player is stuck: kill it, report failure
                    with self.lock:
                        try:
                            self.proc.kill()
                        except Exception:  # noqa: BLE001
                            pass
                    break''')
edit("detect_demo.py", '''    def _cancel_current(self):
        self.last_cut_t = time.monotonic()''', '''    def _cancel_current(self):
        self.cancels += 1                            # v9.3 R2: this end of playback is intentional
        self.last_cut_t = time.monotonic()''')
edit("detect_demo.py", '''    def build_cmd(self, text, priority):''', '''    LEAD_IN_S = 0.7                                  # v9.3 R2: time taken by the spoken "Warning," lead-in

    def _wav_ok(self, path):
        """v9.3 R2: a cached voice file must BE audio (readable WAV with frames), not merely exist."""
        try:
            st = os.stat(path)
            key = (st.st_mtime_ns, st.st_size)
            if self._wav_checked.get(path) == key:
                return True
            with wave.open(path, "rb") as w:
                ok = w.getnframes() > 0 and w.getframerate() > 0 and w.getnchannels() in (1, 2)
            if ok:
                self._wav_checked[path] = key
            return ok
        except Exception:  # noqa: BLE001
            return False

    @staticmethod
    def _launch(cmd):
        """v9.3 R1: start a player; -> (process or None, error text). Never raises."""
        try:
            return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL), None
        except Exception as e:  # noqa: BLE001
            return None, f"{type(e).__name__}: {e}"

    def build_cmd(self, text, priority):''')
edit("detect_demo.py", '''    def _run(self):
        while self.running:
            item = self._take()''', '''    def _run(self):
        """v9.3 R1: the speech worker survives an error in one item; that item is reported as failed."""
        while self.running:
            try:
                self._run_items()
            except Exception as e:  # noqa: BLE001
                print(f"{ts()} SPEECH WORKER ERROR ({type(e).__name__}: {e}): item reported failed, worker continues",
                      flush=True)
                self.log.append(("worker_error", repr(e)))
                self._result(self._cur_seq, "failed:worker-error")
                self.current_prio = None
                time.sleep(0.05)

    def _run_items(self):
        while self.running:
            item = self._take()''')
edit("detect_demo.py", '''            priority, t_enq, seq_id, text, still_valid, protect_s, item_max_age, audio_file = item
''', '''            priority, t_enq, seq_id, text, still_valid, protect_s, item_max_age, audio_file = item
            self._cur_seq = seq_id
''')
edit("detect_demo.py", '''            old_voice = False
            if self.wav_for is not None and not (audio_file and os.path.isfile(audio_file)):''',
     '''            if audio_file and os.path.exists(audio_file) and not self._wav_ok(audio_file):    # v9.3 R2
                print(f"{ts()} voice file for \\"{spoken}\\" is not valid audio ({audio_file}): not used", flush=True)
                self.log.append(("invalid_audio", text))
                audio_file = None
            old_voice = False
            if self.wav_for is not None and not (audio_file and os.path.isfile(audio_file)):''')
edit("detect_demo.py", '''                        if fb and not os.path.isfile(fb):       # a substitute must be a real file
                            fb = None''', '''                        if fb and not self._wav_ok(fb):         # a substitute must be valid audio (v9.3 R2)
                            fb = None''')
edit("detect_demo.py", '''            with self.lock:
                cmd = (["paplay", audio_file] if audio_file and os.path.isfile(audio_file) and self.cmd_for("x")[0] == "spd-say"
                       else self.build_cmd(spoken, priority))
                self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL)
                self.current_start, self.current_protect = time.monotonic(), protect_s
                self.current_prio = priority
                self.current_item = item''', '''            use_files = self.use_files if self.use_files is not None else (self.cmd_for("x")[0] == "spd-say")
            from_file = bool(audio_file and os.path.isfile(audio_file) and use_files)
            # v9.3 R2: the protected part includes the spoken lead-in, so a replacement cannot cut "Warning, ..." early
            protect_eff = protect_s + (self.LEAD_IN_S if protect_s and spoken != text else 0.0)
            cancels0 = self.cancels
            with self.lock:
                proc, err = self._launch(self.file_cmd(audio_file) if from_file else self.build_cmd(spoken, priority))
                if proc is None and from_file and priority >= PRIO_WARNING:
                    # v9.3 R1: the FILE player cannot start; a warning goes to the old voice at once
                    print(f"{ts()} FALLBACK: file player could not start ({err}); \\"{spoken}\\" in the OLD voice", flush=True)
                    self.log.append(("old_voice", text))
                    self.old_voice_used = getattr(self, "old_voice_used", 0) + 1
                    from_file = False
                    proc, err = self._launch(self.build_cmd(spoken, priority))
                if proc is not None:
                    self.proc = proc
                    self.current_start, self.current_protect = time.monotonic(), protect_eff
                    self.current_prio = priority
                    self.current_item = item
            if proc is None:                                 # v9.3 R1: reported, worker alive, next item can play
                self.launch_failures += 1
                self.log.append(("launch_failed", text))
                print(f"{ts()} SPEECH FAILED: player could not be started for \\"{text}\\" ({err})", flush=True)
                self._result(seq_id, "failed:launch")
                continue''')
edit("detect_demo.py", '''                    if time.monotonic() - invalid_since > 0.6 and played >= protect_s:''',
     '''                    if time.monotonic() - invalid_since > 0.6 and played >= protect_eff:''')
edit("detect_demo.py", '''                if protect_s and played >= protect_s:''', '''                if protect_s and played >= protect_eff:''')
edit("detect_demo.py", '''            rc = self.proc.poll()
            self._result(seq_id, "completed" if rc == 0 else f"cut:{time.monotonic() - t_start:.2f}")''',
     '''            rc = self.proc.poll()
            played = time.monotonic() - t_start
            # v9.3 R2: completed / cut BY the Speaker (intentional) / the player FAILED. Elapsed time never turns a
            # failure into a delivery.
            if stuck:
                self.player_failures += 1
                self.log.append(("player_stuck", text))
                print(f"{ts()} SPEECH FAILED: player still running after {played:.1f} s for \\"{text}\\": killed", flush=True)
                status = f"failed:stuck:{played:.2f}"
            elif rc == 0:
                status = "completed"
            elif self.cancels != cancels0 or self.muted or rc is None:
                status = f"cut:{played:.2f}:{protect_eff:.2f}"
            else:
                self.player_failures += 1
                self.log.append(("player_failed", text))
                print(f"{ts()} SPEECH FAILED: player exited with status {rc} after {played:.2f} s for \\"{text}\\"", flush=True)
                status = f"failed:exit{rc}:{played:.2f}"
                if from_file and priority >= PRIO_WARNING and self.running and not self.muted:
                    # the voice FILE could not be played: say the warning in the old voice, once
                    proc2, err2 = self._launch(self.build_cmd(spoken, priority))
                    if proc2 is None:
                        status = "failed:launch"
                    else:
                        print(f"{ts()} FALLBACK: \\"{spoken}\\" repeated in the OLD voice after the file player failed", flush=True)
                        self.log.append(("old_voice", text))
                        self.old_voice_used = getattr(self, "old_voice_used", 0) + 1
                        cancels1, t2 = self.cancels, time.monotonic()
                        with self.lock:
                            self.proc, self.current_start = proc2, t2
                        while proc2.poll() is None and not self.muted and self.running:
                            time.sleep(0.05)
                        rc2, played2 = proc2.poll(), time.monotonic() - t2
                        status = ("completed" if rc2 == 0 else
                                  f"cut:{played2:.2f}:{protect_eff:.2f}" if (self.cancels != cancels1 or self.muted or rc2 is None)
                                  else f"failed:exit{rc2}:{played2:.2f}")
            self._result(seq_id, status)''')

# =================================================================== detect_demo.py : existing filter
edit("detect_demo.py", '''        if status == "started":
            return "started"
        played = float(status.split(":")[1]) if status.startswith("cut:") else None
        if status == "completed" or (played is not None and played >= min_s):''',
     '''        if status == "started":
            u["started"] = now
            return "started"
        # v9.3 R2: completed, or cut BY the Speaker after the protected part ("cut:<played>:<needed>"). A failed
        # player ("failed:...") or a cut without its protected part is not delivered, whatever the elapsed time.
        part = status.split(":")
        cut_ok = (part[0] == "cut" and len(part) >= 3 and float(part[2]) > 0 and float(part[1]) >= float(part[2]))
        if status == "completed" or cut_ok:''')
edit("detect_demo.py", '''    def reevaluate_unspoken(self, now):''', '''    def overdue(self, now, max_s=15.0):
        """v9.3 R1: alerts whose speech has reported nothing final for max_s (stuck player / lost report)."""
        un = getattr(self, "unspoken", set())
        return [tid for tid, u in getattr(self, "_deliv", {}).items()
                if tid not in un and now - u.get("started", u["now"]) > max_s]

    def reevaluate_unspoken(self, now):''')
edit("detect_demo.py", '''        n = 0
        for tid in list(getattr(self, "unspoken", set())):
            if self.is_active(tid):
                n += 1 if self.undo_alert(tid, now, "unspoken while the voice was off") else 0
            else:
                getattr(self, "_deliv", {}).pop(tid, None)
        self.unspoken = set()
        return n''', '''        undone = []
        for tid in list(getattr(self, "unspoken", set())):
            if self.is_active(tid):
                if self.undo_alert(tid, now, "unspoken while the voice was off"):
                    undone.append(tid)
            else:
                getattr(self, "_deliv", {}).pop(tid, None)
        self.unspoken = set()
        return undone                                    # v9.3 R3: the ids, so the hazard layer can be told''')
edit("detect_demo.py", '''        while alert_acks:                            # v9.2 D1: speech reports for the existing warnings
            a_tid, a_st = alert_acks.popleft()
            if flt.delivery(a_tid, a_st, mono) == "undone":''',
     '''        for o_tid in flt.overdue(mono):              # v9.3 R1: no final report for 15 s -> treated as failed
            alert_acks.append((o_tid, "failed:no-report"))
        while alert_acks:                            # v9.2 D1: speech reports for the existing warnings
            a_tid, a_st = alert_acks.popleft()
            a_res = flt.delivery(a_tid, a_st, mono)
            if hz is not None and a_res in ("undone", "unspoken", "delivered"):
                hz.baseline_delivery(a_tid, a_res, mono)                    # v9.3 R3: same attempt, both layers
            if a_res == "undone":''')
edit("detect_demo.py", '''            n_re = flt.reevaluate_unspoken(mono)
            print(f"{ts()} voice is back: {n_re} obstruction(s)''', '''            re_tids = flt.reevaluate_unspoken(mono)
            for r_tid in re_tids:
                if hz is not None:
                    hz.baseline_delivery(r_tid, "undone", mono)             # v9.3 R3
            n_re = len(re_tids)
            print(f"{ts()} voice is back: {n_re} obstruction(s)''')

# =================================================================== hazard_layer.py
edit("hazard_layer.py", '''        self.deliver_min_s = 1.0          # a warning cut off earlier than this was not heard''',
     '''        self.pending_max_s = 15.0         # v9.3 R1: no final speech report for this long -> treated as failed
        self.revoked_bids = {}            # v9.3 R3: existing-filter track id -> time its coverage was revoked''')
edit("hazard_layer.py", '''                if t.link == alert["id"] and t.warned is None and (t.link_n >= self.link_stable or t.link_iou >= 0.3):
                    t.warned = (now, t.z_now(), "baseline")''',
     '''                if t.link == alert["id"] and t.warned is None and (t.link_n >= self.link_stable or t.link_iou >= 0.3):
                    t.warned = (now, t.z_now(), "baseline")
                    t.cover_bid = alert["id"]                # v9.3 R3: WHICH existing warning justifies this''')
edit("hazard_layer.py", '''            self.recent_alerts.append((now, list(alert["box"]), alert.get("label")))''',
     '''            self.recent_alerts.append((now, list(alert["box"]), alert.get("label"), alert["id"]))
            self.revoked_bids.pop(alert["id"], None)         # a NEW attempt for that track''')
edit("hazard_layer.py", '''        baseline_alerted = {b["id"] for b in baseline if b["alerted"]}
        for t in self.tracks:                     # linked to an already-warned baseline object: covered (no repeat)
            if t.warned is None and t.link in baseline_alerted and t.link_n >= self.link_stable:
                t.warned = (now, t.z_now(), "baseline earlier")''',
     '''        baseline_alerted = {b["id"] for b in baseline if b["alerted"]}
        # v9.3 R3: coverage inherited from an existing warning lasts only while that warning stands. If its track is
        # still in view but no longer alerted (the alert was undone: not delivered), the coverage is revoked.
        present = {b["id"]: b["alerted"] for b in baseline}
        for t in self.tracks:
            if (t.warned is not None and "baseline" in str(t.warned[2]) and now - t.warned[0] > 0.2
                    and getattr(t, "cover_bid", None) in present and not present[t.cover_bid]):
                self._revoke(t, now, "existing warning for track #%s is no longer standing" % t.cover_bid)
        for t in self.tracks:                     # linked to an already-warned baseline object: covered (no repeat)
            if (t.warned is None and t.link in baseline_alerted and t.link_n >= self.link_stable
                    and t.link not in self.revoked_bids):
                t.warned = (now, t.z_now(), "baseline earlier")
                t.cover_bid = t.link''')
edit("hazard_layer.py", '''                t.warned = (now, t.z_now(), "baseline same place")''',
     '''                t.warned = (now, t.z_now(), "baseline same place")
                t.cover_bid = dup[0][3] if len(dup[0]) > 3 else None''')
edit("hazard_layer.py", '''    def ack(self, ptrack, status):''', '''    def _revoke(self, t, now, why):
        """v9.3 R3: take back a coverage inherited from the existing filter."""
        bid = getattr(t, "cover_bid", None)
        t.warned, t.cover_bid = None, None
        t.defer_since = None              # the existing filter gets its 1.5 s to retry first (no double warning)
        self.n["coverage_revoked"] = self.n.get("coverage_revoked", 0) + 1
        self._write({"kind": "coverage_revoked", "ptrack": t.id, "baseline_id": bid, "why": why}, now)

    def baseline_delivery(self, bid, result, now):
        """Main loop: what became of the existing filter's warning for its track `bid`.
        'undone'    not delivered -> every coverage inherited from that attempt is revoked
        'unspoken'  the voice was off -> the coverage is marked unspoken (evaluated again when the voice returns)
        'delivered' playback completed -> the coverage stands"""
        mine = [t for t in self.tracks if getattr(t, "cover_bid", None) == bid and t.warned is not None]
        if result == "undone":
            self.revoked_bids[bid] = now
            self.recent_alerts = [a for a in self.recent_alerts if not (len(a) > 3 and a[3] == bid)]
            for t in mine:
                self._revoke(t, now, "existing warning for track #%s was not delivered" % bid)
        elif result == "unspoken" and self.require_ack:
            for t in mine:
                t.warned_before = None
                t.warned = (t.warned[0], t.warned[1], "unspoken:baseline")
            self._write({"kind": "coverage_unspoken", "baseline_id": bid, "tracks": [t.id for t in mine]}, now)
        elif result == "delivered":
            self._write({"kind": "coverage_confirmed", "baseline_id": bid, "tracks": [t.id for t in mine]}, now)
        for k in [k for k, v in self.revoked_bids.items() if now - v > 60.0]:
            del self.revoked_bids[k]

    def ack(self, ptrack, status):''')
edit("hazard_layer.py", '''    def _take_acks(self, now):
        while self.acks:''', '''    def _take_acks(self, now):
        for pid, pend in list(self.pending.items()):    # v9.3 R1: bounded - a silent or stuck speech side is a failure
            if now - pend.get("started", pend["t"]) > self.pending_max_s:
                self.acks.append((pid, "failed:no-report"))
        while self.acks:''')
edit("hazard_layer.py", '''            played = float(status.split(":")[1]) if status.startswith("cut:") else None
            delivered = status == "completed" or (played is not None and played >= self.deliver_min_s)''',
     '''            # v9.3 R2: playback completed, or cut BY the Speaker after its protected part ("cut:<played>:<needed>").
            # "failed:..." (player error, launch error, no report) is never delivered, whatever the elapsed time.
            part = status.split(":")
            delivered = status == "completed" or (part[0] == "cut" and len(part) >= 3 and float(part[2]) > 0
                                                  and float(part[1]) >= float(part[2]))''')
# R3, found by case R3f: at unmute the layer warned at once and the existing filter re-alerted 0.4 s later (two
# warnings for one object). The "let the existing filter speak first" timer had started long before; it restarts
# when a coverage is revoked (above) and when an unspoken mark is cleared at unmute (here).
edit("hazard_layer.py", '''                    t.warned = None if (b is None or str(b[2]).startswith("unspoken")) else b
                    n += 1''', '''                    t.warned = None if (b is None or str(b[2]).startswith("unspoken")) else b
                    t.defer_since = None                     # v9.3 R3
                    n += 1''')
print("dev_v93: source fixes applied")

# =================================================================== tests and tooling (R4)
T = os.path.join(D, "tests")
s = open(os.path.join(T, "_buildroot.py")).read()
old = '''def finish(fails, summary=None):
    """Print the verdict and the provenance, then exit: 0 all passed, 1 failed checks, 3 wrong build loaded."""
    mods = loaded()'''
assert s.count(old) == 1
s = s.replace(old, '''_printed = [False]


def _at_exit():
    """v9.3 R4: provenance in EVERY test log, also for tests that end with their own sys.exit(). A module loaded from
    another build turns the exit status into 3."""
    if _printed[0]:
        return
    _printed[0] = True
    mods = loaded()
    print(f"BUILD ROOT {ROOT}")
    for name, p, h, where in mods:
        print(f"PROVENANCE {where:11s} {name:22s} {p}  sha256 {h[:16]}")
    wrong = [m for m in mods if m[3] == "OTHER BUILD"]
    sys.stdout.flush()
    if wrong:
        print(f"WRONG BUILD: {len(wrong)} module(s) loaded from outside {ROOT}", flush=True)
        os._exit(3)


import atexit  # noqa: E402

atexit.register(_at_exit)


def finish(fails, summary=None):
    """Print the verdict and the provenance, then exit: 0 all passed, 1 failed checks, 3 wrong build loaded."""
    _printed[0] = True
    mods = loaded()''')
old = '''        if not p.startswith(SAFESTEP + os.sep):
            continue'''
assert s.count(old) == 1
s = s.replace(old, '''        if not (p.startswith(SAFESTEP + os.sep) or p.startswith(ROOT + os.sep) or p.startswith(TESTS + os.sep)):
            continue                                  # (a build outside ~/safestep is still reported)''')
open(os.path.join(T, "_buildroot.py"), "w").write(s)

HIST ={"test_v76.py", "test_ports.py", "test_regress_v80.py"}
added = []
for fn in sorted(os.listdir(T)):
    if not (fn.startswith("test_") and fn.endswith(".py")) or fn in HIST:
        continue
    p = os.path.join(T, fn)
    s = open(p).read()
    if "import _buildroot" not in s:
        m = re.search(r"^(import |from )", s, re.M)
        s = s[:m.start()] + "import _buildroot  # noqa: F401  v9.3 R4: provenance in this test's log\n" + s[m.start():]
        open(p, "w").write(s)
        added.append(fn)
print("dev_v93: provenance import added to:", ", ".join(added))


def tedit(fn, old, new):
    p = os.path.join(T, fn)
    s = open(p).read()
    assert s.count(old) == 1, f"{fn}: anchor found {s.count(old)} times:\n{old[:120]}"
    open(p, "w").write(s.replace(old, new))


# The V1d case used this .py file as a stand-in for "a voice file that exists". v9.3 validates audio, so the stand-in
# must BE audio. Expectation unchanged: a named warning without its own file uses the generic phrase in Buddy's voice.
tedit("test_audit_v92.py", '''    sp.wav_for = lambda text: __file__ if text == "Obstacle ahead. Please pause." else None   # any regular file: the stub player never opens it''',
      '''    import wave as _wave
    _gen = os.path.join(tempfile.mkdtemp(), "generic.wav")
    with _wave.open(_gen, "wb") as _w:                 # a real (silent) WAV: v9.3 validates cached audio
        _w.setnchannels(1)
        _w.setsampwidth(2)
        _w.setframerate(22050)
        _w.writeframes(b"\\x00\\x00" * 4000)
    sp.wav_for = lambda text: _gen if text == "Obstacle ahead. Please pause." else None''')

# runner: aggregate exit status, provenance required in every log
p = os.path.join(T, "run_tests_v92.sh")
s = open(p).read()
old1 = '''  other=$(grep -c "OTHER BUILD" "$OUT/${t%.py}.log")
  if [ $rc -eq 0 ] && [ "$nf" -eq 0 ] && [ "$other" -eq 0 ]; then pass=$((pass+1)); st=PASS; else fail=$((fail+1)); st=FAIL; fi'''
new1 = '''  other=$(grep -c "OTHER BUILD" "$OUT/${t%.py}.log")
  prov=$(grep -c "^PROVENANCE" "$OUT/${t%.py}.log")
  if [ $rc -eq 0 ] && [ "$nf" -eq 0 ] && [ "$other" -eq 0 ] && [ "$prov" -gt 0 ]; then pass=$((pass+1)); st=PASS; else fail=$((fail+1)); st=FAIL; fi'''
old2 = '''  echo "$st  $t  exit=$rc  FAIL-lines=$nf  other-build-modules=$other  | $last"'''
new2 = '''  echo "$st  $t  exit=$rc  FAIL-lines=$nf  other-build-modules=$other  provenance-lines=$prov  | $last"'''
old3 = '''echo "TOTAL test files: pass $pass, fail $fail, loaded another build $wrong"
echo RUN_DONE
} > "$OUT/SUMMARY.txt" 2>&1'''
new3 = '''echo "TOTAL test files: pass $pass, fail $fail, loaded another build $wrong"
echo "$fail $wrong" > "$OUT/.status"
echo RUN_DONE
} > "$OUT/SUMMARY.txt" 2>&1
# v9.3 R4: the runner's own exit status carries the result (a test with no provenance counts as failed above)
read -r FAILED WRONG < "$OUT/.status"
rm -f "$OUT/.status"
[ "${FAILED:-1}" -eq 0 ] && [ "${WRONG:-1}" -eq 0 ] || exit 1
exit 0'''
for a, b in ((old1, new1), (old2, new2), (old3, new3)):
    assert s.count(a) == 1, a[:80]
    s = s.replace(a, b)
s = s.replace('B=$(realpath "${1:-$HOME/safestep/dev_v92}")', 'B=$(realpath "${1:-$(dirname "$(dirname "$(realpath "$0")")")}")')
s = s.replace('OUT=${2:-$HOME/safestep/checks/audit_v92/after}', 'OUT=${2:-$HOME/safestep/checks/audit_v93/after}')
open(p, "w").write(s)
print("dev_v93: runner and provenance fixes applied")
