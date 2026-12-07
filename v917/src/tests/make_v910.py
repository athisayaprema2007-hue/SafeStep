#!/usr/bin/env python3
"""Build dev_v910 (SafeStep v9.10) from dev_v99 (read only): the one finding of the independent review of v9.9.
No feature, no perception change, no change to when a warning is decided or how it is queued. Rebuildable.

X exit order   A player that had ALREADY exited with an error was reported "cut ... mute" if mute happened before the
               playback thread collected the exit; after the protected 1.3 s the filter then counted the failed
               warning as delivered. Two causes in Speaker:
                 _cancel_current recorded the reason before looking whether the player was still running;
                 _watch called the end "ours" whenever a global cancel counter had moved or the voice was muted NOW.
               Now a cancellation is recorded only when it actually signals a player that is still running, and it is
               recorded FOR THAT PROCESS (the process object). _watch treats an end as a cut only if that same process
               was signalled by a cancel, or if the thread itself has to stop a player that is still running. A player
               that exited by itself keeps its own result: exit 0 -> completed, an error -> failed, whatever the mute
               state is afterwards.
Unchanged: a running player that is cancelled and exits 0 (the real file player) is still a cut with its reason;
urgent interruption, queue clearing, fallback, attempt numbers, the delivery rule."""
import os
import shutil

D = os.path.expanduser("~/safestep/dev_v910")
SRC = os.path.expanduser("~/safestep/dev_v99")
OWN, PREV = os.path.basename(D), os.path.basename(SRC)

if not os.path.isdir(D):
    def _skip(d, names):
        if os.path.realpath(d) == os.path.realpath(os.path.join(SRC, "logs")):
            return names
        return [n for n in names if n == "__pycache__" or n.endswith(".pyc")]
    shutil.copytree(SRC, D, symlinks=True, ignore=_skip)
for _f in ("detect_demo.py", "start.sh", os.path.join("tests", "run_tests.sh"), os.path.join("historical", "README.txt")):
    shutil.copy2(os.path.join(SRC, _f), os.path.join(D, _f))
os.makedirs(os.path.join(D, "historical", "docs"), exist_ok=True)
for _f in ("README_V99_REVIEW.md", "SHA256SUMS_v99.txt"):
    if os.path.exists(os.path.join(D, _f)):
        shutil.move(os.path.join(D, _f), os.path.join(D, "historical", "docs", _f))


def edit(path, old, new, count=1):
    p = os.path.join(D, path)
    s = open(p).read()
    n = s.count(old)
    assert n == count, f"{path}: anchor found {n} times, expected {count}:\n{old[:160]}"
    open(p, "w").write(s.replace(old, new))


# =================================================================== names of the build (no behaviour)
edit("start.sh", "# SafeStep dev_v99 (NOT VALIDATED)", "# SafeStep dev_v910 (NOT VALIDATED)")
edit("start.sh", "L=$HOME/safestep/logs/v99_$(date", "L=$HOME/safestep/logs/v910_$(date")
edit(os.path.join("tests", "run_tests.sh"), "OUT=${2:-$HOME/safestep/checks/audit_v99/after}",
     "OUT=${2:-$HOME/safestep/checks/audit_v910/after}")
edit(os.path.join("historical", "README.txt"), "historical/ - NOT PART OF dev_v99", "historical/ - NOT PART OF dev_v910")
edit("detect_demo.py", 'VERSION_LABEL = ("SafeStep v9.9 DEV (v9.8 + the reason a playback was ended travels with its report; ',
     'VERSION_LABEL = ("SafeStep v9.10 DEV (v9.9 + a player that already exited keeps its own result when mute follows; '
     'the reason a playback was ended travels with its report; ')

# =================================================================== X: a cancel is recorded for the process it signals
edit("detect_demo.py", '''        self.cut_why = None                          # v9.9 R: why the CURRENT playback was ended by the Speaker
''', '''        self.cut_why = None                          # v9.9 R: why the CURRENT playback was ended by the Speaker
        self.cut_proc = None                         # v9.10 X: the player PROCESS that a cancel actually signalled
''')
edit("detect_demo.py", '''        self.cancels += 1                            # v9.3 R2: this end of playback is intentional
        if self.cut_why is None:
            self.cut_why = why                       # v9.9 R: recorded NOW, for the playback it ends (first reason wins)
        self.last_cut_t = time.monotonic()
        with self.lock:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()''', '''        self.cancels += 1                            # (kept as a counter; no longer used to classify an end)
        self.last_cut_t = time.monotonic()
        with self.lock:
            if self.proc and self.proc.poll() is None:
                # v9.10 X: recorded only when a player that is STILL RUNNING is signalled, and for that process.
                # A player that has already exited was not ended by this call: nothing is recorded for it, so a
                # later mute cannot turn its own result (completed / failed) into a cut. First reason wins.
                if self.cut_proc is not self.proc:
                    self.cut_proc, self.cut_why = self.proc, why
                self.proc.terminate()''')
edit("detect_demo.py", '''        ended_by_us = self.cancels != cancels0 or self.muted or not self.running
''', '''        # v9.10 X: "ours" only if a cancel signalled THIS process while it was running, or if this thread now has to
        # stop a player that is still running (voice off / shutting down). Not: a counter that moved for another
        # playback, and not the mute state at this later moment.
        signalled = self.cut_proc is proc
        ended_by_us = signalled or (rc is None and not stuck)
''')
edit("detect_demo.py", '''            return f"cut:{played:.2f}:{protect_eff:.2f}:{self.cut_why or seen_off or 'stop'}"''',
     '''            return f"cut:{played:.2f}:{protect_eff:.2f}:{(self.cut_why if signalled else None) or seen_off or 'stop'}"''')

print(f"{OWN}: built from {PREV}; a player that already exited keeps its own result when mute follows")
