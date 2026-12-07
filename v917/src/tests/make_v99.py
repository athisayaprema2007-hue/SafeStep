#!/usr/bin/env python3
"""Build dev_v99 from dev_v98 (read only): the one finding of the independent review of v9.8 (2026-11-15).
No feature, no perception change, no change to when a warning is decided or how it is queued. Rebuildable.

R reason   v9.8 decided "was this withdrawal caused by the voice being off?" from the speaker's mute state at the
           moment the main loop READ the report. A mute cut read after unmute counted as a failure; a genuine player
           failure read while muted was exempted. Now the Speaker records WHY it ended a playback or cleared a queued
           phrase at the moment it does so, and that reason travels in the report of that numbered attempt:
               cut:<played>:<needed>:<why>      why = mute | shutdown | stop | interrupt | invalid | replaced | stop_chat
               dropped:cleared:<why>            why = mute | shutdown | stop
           The existing filter exempts a withdrawal from the "3 undelivered attempts -> wait 10 s" count only when the
           report itself says mute (or the voice is disabled). The main loop no longer looks at the speaker's state.
           "completed", "failed:...", the played/needed fields and the delivery rule are unchanged; both layers already
           read only the first three fields of a cut report."""
import os
import shutil

D = os.path.expanduser("~/safestep/dev_v99")
SRC = os.path.expanduser("~/safestep/dev_v98")
OWN, PREV = os.path.basename(D), os.path.basename(SRC)

if not os.path.isdir(D):
    def _skip(d, names):
        if os.path.realpath(d) == os.path.realpath(os.path.join(SRC, "logs")):
            return names
        return [n for n in names if n == "__pycache__" or n.endswith(".pyc")]
    shutil.copytree(SRC, D, symlinks=True, ignore=_skip)
for _f in ("detect_demo.py", "start.sh", os.path.join("tests", "run_tests.sh"), os.path.join("historical", "README.txt"),
           os.path.join("tests", "test_backoff_v98.py")):
    shutil.copy2(os.path.join(SRC, _f), os.path.join(D, _f))
os.makedirs(os.path.join(D, "historical", "docs"), exist_ok=True)
for _f in ("README_V98_REVIEW.md", "SHA256SUMS_v98.txt"):
    if os.path.exists(os.path.join(D, _f)):
        shutil.move(os.path.join(D, _f), os.path.join(D, "historical", "docs", _f))


def edit(path, old, new, count=1):
    p = os.path.join(D, path)
    s = open(p).read()
    n = s.count(old)
    assert n == count, f"{path}: anchor found {n} times, expected {count}:\n{old[:160]}"
    open(p, "w").write(s.replace(old, new))


# =================================================================== names of the build (no behaviour)
edit("start.sh", "# SafeStep dev_v98 (NOT VALIDATED)", "# SafeStep dev_v99 (NOT VALIDATED)")
edit("start.sh", "L=$HOME/safestep/logs/v98_$(date", "L=$HOME/safestep/logs/v99_$(date")
edit(os.path.join("tests", "run_tests.sh"), "OUT=${2:-$HOME/safestep/checks/audit_v98/after}",
     "OUT=${2:-$HOME/safestep/checks/audit_v99/after}")
edit(os.path.join("historical", "README.txt"), "historical/ - NOT PART OF dev_v98", "historical/ - NOT PART OF dev_v99")
edit("detect_demo.py", 'VERSION_LABEL = ("SafeStep v9.8 DEV (v9.7 + hazards decided while muted are re-evaluated at unmute also from the revival cache; ',
     'VERSION_LABEL = ("SafeStep v9.9 DEV (v9.8 + the reason a playback was ended travels with its report; hazards decided '
     'while muted are re-evaluated at unmute also from the revival cache; ')

# =================================================================== R: the Speaker records WHY, when it happens
edit("detect_demo.py", '''    def _clear(self):
        with self.cv:
            gone = [it[2] for it in self.items]
            self.items.clear()
        for seq_id in gone:
            self._result(seq_id, "dropped:cleared")

    def _cancel_current(self):
        self.cancels += 1                            # v9.3 R2: this end of playback is intentional
        self.last_cut_t = time.monotonic()''', '''    def _clear(self, why="stop"):
        with self.cv:
            gone = [it[2] for it in self.items]
            self.items.clear()
        for seq_id in gone:
            self._result(seq_id, "dropped:cleared:" + why)      # v9.9 R: why the queue was cleared

    def _cancel_current(self, why="stop"):
        self.cancels += 1                            # v9.3 R2: this end of playback is intentional
        if self.cut_why is None:
            self.cut_why = why                       # v9.9 R: recorded NOW, for the playback it ends (first reason wins)
        self.last_cut_t = time.monotonic()''')
edit("detect_demo.py", '''    def stop(self):
        self._clear()
        self._cancel_current()
''', '''    def stop(self, why="stop"):
        self._clear(why)
        self._cancel_current(why)
''')
edit("detect_demo.py", '''            self.log.append(("chat_stopped", ""))
            self._cancel_current()''', '''            self.log.append(("chat_stopped", ""))
            self._cancel_current("stop_chat")''')
edit("detect_demo.py", '''        self.muted = not self.muted
        if self.muted:
            self.stop()''', '''        self.muted = not self.muted
        if self.muted:
            self.stop("mute")                        # v9.9 R''')
edit("detect_demo.py", '''    def close(self):
        self.running = False
        if self.enabled:
            self.stop()''', '''    def close(self):
        self.running = False
        if self.enabled:
            self.stop("shutdown")                    # v9.9 R''')
edit("detect_demo.py", '''            item = self.current_item
            self._cancel_current()''', '''            item = self.current_item
            self._cancel_current("interrupt")        # v9.9 R''')
edit("detect_demo.py", '''                        and not getattr(still_valid, "finish_once_started", False)):       # v9.6 K
                    self._cancel_current()''', '''                        and not getattr(still_valid, "finish_once_started", False)):       # v9.6 K
                    self._cancel_current("invalid")''')
edit("detect_demo.py", '''                if waiting:
                    self._cancel_current()
                    self.replaced += 1''', '''                if waiting:
                    self._cancel_current("replaced")
                    self.replaced += 1''')
# the reason belongs to ONE playback: cleared where the playback's cancel counter is taken
edit("detect_demo.py", '''
            cancels0 = self.cancels
''', '''
            cancels0 = self.cancels
            self.cut_why = None                      # v9.9 R: no reason yet for the playback that starts now
''')
edit("detect_demo.py", '''                    cancels0 = self.cancels
''', '''                    cancels0 = self.cancels
                    self.cut_why = None              # v9.9 R (the fallback playback is a new playback)
''')
edit("detect_demo.py", '''        self.current_start, self.current_protect = 0.0, 0.0
''', '''        self.current_start, self.current_protect = 0.0, 0.0
        self.cut_why = None                          # v9.9 R: why the CURRENT playback was ended by the Speaker
''')
edit("detect_demo.py", '''        proc = self.proc
        invalid_since, stuck = None, False
        while proc.poll() is None:
            if self.muted or not self.running:
                break''', '''        proc = self.proc
        invalid_since, stuck, seen_off = None, False, None
        while proc.poll() is None:
            if self.muted or not self.running:
                seen_off = "mute" if self.muted else "shutdown"     # v9.9 R: what THIS thread saw when it stopped
                break''')
edit("detect_demo.py", '''        if ended_by_us or rc is None:
            return f"cut:{played:.2f}:{protect_eff:.2f}"''', '''        if ended_by_us or rc is None:
            # v9.9 R: the reason recorded when the playback was ended (a cancel call, or what this thread saw);
            # "stop" if neither is known. It is never worked out later from the speaker's state.
            return f"cut:{played:.2f}:{protect_eff:.2f}:{self.cut_why or seen_off or 'stop'}"''')
edit("detect_demo.py", '''        -> "completed" | "cut:<played>:<needed>" (ended BY the Speaker) | "failed:<why>"."""''',
     '''        -> "completed" | "cut:<played>:<needed>:<why>" (ended BY the Speaker; v9.9: with the reason) | "failed:<why>"."""''')

# =================================================================== R: the filter reads the reason from the report
edit("detect_demo.py", '''        return self.undo_alert(tid, now, status, voice_off=voice_off)
''', '''        return self.undo_alert(tid, now, status, voice_off=voice_off or self.voice_off_report(status))

    @staticmethod
    def voice_off_report(status):
        """v9.9 R: was this alert withdrawn because the voice was switched off? Answered from the reason the Speaker
        put into the report when it ended the playback or cleared the queue ("cut:<played>:<needed>:mute",
        "dropped:cleared:mute") - never from the speaker's state when the report is read. A report without a reason
        (older format) is not exempt."""
        p = str(status).split(":")
        if p[0] == "cut":
            return len(p) >= 4 and p[3] in ("mute", "disabled")
        if p[0] == "dropped":
            return len(p) >= 3 and p[1] == "cleared" and p[2] in ("mute", "disabled")
        return False
''')
edit("detect_demo.py", '''            a_res = flt.delivery(a_tid, a_st, mono, attempt=a_att,
                                 voice_off=not (speaker.enabled and not speaker.muted))      # v9.8 M''',
     '''            a_res = flt.delivery(a_tid, a_st, mono, attempt=a_att)    # v9.9 R: the reason is IN the report (a_st)''')

# =================================================================== a test whose EXPECTATION was the v9.8 mechanism
# test_backoff_v98.py M5 asserted that the main loop passes the speaker's CURRENT state with each report. That is the
# mechanism the review found wrong. M1-M4 (behaviour) are unchanged; M5 now asserts the corrected mechanism.
edit(os.path.join("tests", "test_backoff_v98.py"), '''    check("M5 the main loop passes the voice state with every speech report", i >= 0
          and "voice_off=not (speaker.enabled and not speaker.muted)" in src[i:i + 260], src[i:i + 200])''',
     '''    # v9.9: the expectation was "passes the speaker's current state". The review of v9.8 showed that is the wrong
    # source (it is the state when the report is READ). Now: the call does not look at the speaker at all.
    j = src.find("\\n", i)
    check("M5 (mechanism changed in v9.9) the main loop does not classify a report from the speaker's current state",
          i >= 0 and "speaker." not in src[i:src.find("\\n", j + 1)], src[i:i + 200])''')

print(f"{OWN}: built from {PREV}; the reason a playback was ended travels with its report")
