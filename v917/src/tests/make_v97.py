#!/usr/bin/env python3
"""Build dev_v97 from dev_v96 (read only): ONE queue-policy change, the owner's decision of 2026-11-15:
an obstacle warning that is playing is finished before another warning of EQUAL priority starts.
No feature, no detection threshold, no change to when a warning is decided. Rebuildable.

Q1 say()     an equal-priority obstacle warning no longer cancels a playing obstacle warning (it used to, once the
             playing one's protected 1.3 s were over). It still interrupts an equal-priority message that is NOT an
             obstacle warning (no protected part), as before.
Q2 _watch()  a waiting warning of equal priority no longer takes over when the protected part ends. A waiting
             message of HIGHER priority still does.
Q3 queue     the time an OBSTACLE warning spent waiting behind a playing obstacle warning does not count towards its staleness limit
             (at most 4 s of allowance). Otherwise a warning that waited for the sentence to finish would be dropped
             as stale. It is still dropped before it starts if its obstruction has gone.
Unchanged: mute and a higher-priority (urgent) warning end the playback at once; the playback limit; the delivery
rule; the pre-start validity check. Two warnings of the same priority (also two urgent ones) are said one after the
other, each to its end."""
import os
import shutil

D = os.path.expanduser("~/safestep/dev_v97")
SRC = os.path.expanduser("~/safestep/dev_v96")
OWN, PREV = os.path.basename(D), os.path.basename(SRC)

if not os.path.isdir(D):
    def _skip(d, names):
        if os.path.realpath(d) == os.path.realpath(os.path.join(SRC, "logs")):
            return names
        return [n for n in names if n == "__pycache__" or n.endswith(".pyc")]
    shutil.copytree(SRC, D, symlinks=True, ignore=_skip)
for _f in ("detect_demo.py", "start.sh", os.path.join("tests", "run_tests.sh"), os.path.join("historical", "README.txt"),
           os.path.join("tests", "test_live_v96.py"), os.path.join("tests", "test_review3_v94.py"),
           os.path.join("tests", "test_delivery_v93.py")):
    shutil.copy2(os.path.join(SRC, _f), os.path.join(D, _f))
os.makedirs(os.path.join(D, "historical", "docs"), exist_ok=True)
for _f in ("README_V96_REVIEW.md", "SHA256SUMS_v96.txt"):
    if os.path.exists(os.path.join(D, _f)):
        shutil.move(os.path.join(D, _f), os.path.join(D, "historical", "docs", _f))


def edit(path, old, new, count=1):
    p = os.path.join(D, path)
    s = open(p).read()
    n = s.count(old)
    assert n == count, f"{path}: anchor found {n} times, expected {count}:\n{old[:160]}"
    open(p, "w").write(s.replace(old, new))


# =================================================================== names of the build (no behaviour)
edit("start.sh", "# SafeStep dev_v96 (NOT VALIDATED)", "# SafeStep dev_v97 (NOT VALIDATED)")
edit("start.sh", "L=$HOME/safestep/logs/v96_$(date", "L=$HOME/safestep/logs/v97_$(date")
edit(os.path.join("tests", "run_tests.sh"), "OUT=${2:-$HOME/safestep/checks/audit_v96/after}",
     "OUT=${2:-$HOME/safestep/checks/audit_v97/after}")
edit(os.path.join("historical", "README.txt"), "historical/ - NOT PART OF dev_v96", "historical/ - NOT PART OF dev_v97")
edit("detect_demo.py", 'VERSION_LABEL = ("SafeStep v9.6 DEV (v9.5 + cut reported by who ended the playback, started hazard warnings '
     'play to the end; ',
     'VERSION_LABEL = ("SafeStep v9.7 DEV (v9.6 + a playing obstacle warning is finished before an equal-priority one; '
     'cut reported by who ended the playback, started hazard warnings play to the end; ')

# =================================================================== Q1: say() - no equal-priority cancel
edit("detect_demo.py", '''        # equal priority: only an obstacle warning (protected) interrupts, and only outside the current
        # message's protection; other equal-priority messages queue behind it as in v7.1
        if priority > cur or (priority == cur and protect_s > 0 and played >= self.current_protect):''',
     '''        # equal priority: an obstacle warning (protected) interrupts only a message that is NOT an obstacle warning
        # (no protected part). v9.7 Q1 (owner 2026-11-15): a playing obstacle warning is FINISHED first; the new one
        # waits in the queue. Other equal-priority messages queue behind it as in v7.1.
        if priority > cur or (priority == cur and protect_s > 0 and not (self.current_protect or 0.0) > 0.0):''')

# =================================================================== Q2: _watch() - no equal-priority takeover
edit("detect_demo.py", '''                # protection over: an equal-priority warning that waited for it may now take over
                with self.cv:
                    waiting = [it for it in self.items if it[0] >= priority and it[5] > 0''',
     '''                # protection over: a HIGHER-priority warning that is waiting takes over. v9.7 Q2: an equal-priority
                # one no longer does - the sentence that is playing is finished first.
                with self.cv:
                    waiting = [it for it in self.items if it[0] > priority and it[5] > 0''')

# =================================================================== Q3: waiting behind a warning is not staleness
edit("detect_demo.py", '''            if age > (item_max_age if item_max_age is not None else self.max_age):
                self.dropped_stale += 1''', '''            # v9.7 Q3: time spent waiting behind a PLAYING warning is not staleness (at most 4 s of allowance); the
            # validity check below still drops a warning whose obstruction has gone
            wb = getattr(self, "warn_busy", (0.0, 0.0))
            waited = (max(0.0, min(wb[1], time.monotonic()) - max(wb[0], t_enq))
                      if (priority >= PRIO_WARNING and protect_s > 0) else 0.0)         # obstacle warnings only
            if age - min(waited, 4.0) > (item_max_age if item_max_age is not None else self.max_age):
                self.dropped_stale += 1''')
edit("detect_demo.py", '''                    status = self._watch(text, priority, still_valid, protect_s, protect_eff, self.current_start, cancels0)
            self._result(seq_id, status)''', '''                    status = self._watch(text, priority, still_valid, protect_s, protect_eff, self.current_start, cancels0)
            if priority >= PRIO_WARNING and protect_s > 0:
                self.warn_busy = (t_start, time.monotonic())     # v9.7 Q3: when an obstacle warning occupied the voice
            self._result(seq_id, status)''')

# =================================================================== tests whose EXPECTATION was the old policy
# Three cases asserted that a waiting equal-priority warning takes over after the protected 1.3 s. That is the
# behaviour the owner changed. Each case keeps its scenario; only the expected outcome follows the new policy.
T = os.path.join("tests", "test_live_v96.py")
edit(T, '''    wait_for(lambda: bool(final(g1)), 3.0)
    st = final(g1)[0] if final(g1) else "none"
    p, n = played_needed(st)
    sp.close()
    check("S4 a warning replaced by a waiting warning AFTER its protected part is reported cut with played >= needed "
          "(delivered by the existing rule), not 'completed'", p is not None and p >= n > 0, g1)''',
     '''    wait_for(lambda: bool(final(g1)), 5.0)
    st = final(g1)[0] if final(g1) else "none"
    sp.close()
    # v9.7: the expectation was "replaced after its protected part -> cut with played >= needed". The owner changed
    # the policy: a playing obstacle warning is finished first. Same scenario, new expected outcome.
    check("S4 (policy changed in v9.7) a waiting equal-priority warning does NOT replace the playing one: the first "
          "ends by itself and is reported completed", st == "completed", g1)''')
T = os.path.join("tests", "test_review3_v94.py")
edit(T, '''    sp = fallback_speaker(["sleep", "60"])
    g1a, g2a = [], []''', '''    sp = fallback_speaker(["sleep", "2.0"])                # v9.7: a fallback "clip" of 2 s (was: never ending)
    g1a, g2a = [], []''')
edit(T, '''    check("P4 during the fallback, a waiting warning takes over after the protected part (as in primary playback)",
          st1.startswith("cut:") and g2a == ["started", "completed"], (g1a, g2a))''',
     '''    # v9.7: the expectation was "takes over after the protected part" (cut). Policy changed by the owner.
    check("P4 (policy changed in v9.7) during the fallback, a waiting equal-priority warning does NOT take over: the "
          "fallback plays to its end (completed), then the waiting warning plays (as in primary playback)",
          st1 == "completed" and g2a == ["started", "completed"], (g1a, g2a))''')
T = os.path.join("tests", "test_delivery_v93.py")
edit(T, '''    check("R2f control: a warning replaced AFTER its protected part by the next warning counts as played (no ping-pong)",
          st_rep.startswith("cut:") and len(o) == 1, (st_rep, o))''',
     '''    # v9.7: the expectation was "replaced after its protected part -> cut, counts as played". Policy changed by the
    # owner: the next equal-priority warning waits, so the first completes. Still one decision (no ping-pong).
    check("R2f (policy changed in v9.7) control: a warning is NOT replaced by the next equal-priority warning: it "
          "completes and counts as played (no ping-pong)", st_rep == "completed" and len(o) == 1, (st_rep, o))''')

print(f"{OWN}: built from {PREV}; a playing obstacle warning is finished before an equal-priority one")
