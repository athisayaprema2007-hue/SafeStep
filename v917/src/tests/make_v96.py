#!/usr/bin/env python3
"""Build dev_v96 from dev_v95 (read only): the two findings of the live listening check of v9.5 (2026-11-15).
No feature, no detection threshold, no change to when a warning is decided. Area suppression stays OFF; new-layer
speech stays opt-in. Rebuildable: the edited files are copied from dev_v95 again on every run.

S status   whether a playback was CUT is decided by who ended it, not by the player's exit code. The real file
           player (paplay) exits 0 when it is stopped, so every stopped clip was reported "completed" and counted
           as delivered, however little of it had played. Now: ended by the Speaker (interruption, mute, obstacle
           gone, waiting warning) -> "cut:<played>:<needed>"; ended by itself with exit 0 -> "completed".
K keep     a hazard-layer warning that has STARTED plays to its end even if its obstruction is briefly not seen.
           (Live: both warnings lost their endings after 1.4 s / 1.7 s of 2.3 s / 2.0 s clips.) Unchanged: a
           queued warning whose obstruction has gone is still dropped before it starts; mute, an urgent warning
           and a waiting warning after the protected part still end it; the playback limit still applies. Only the
           hazard layer's call opts in (owner's decision 2026-11-15); every other caller behaves as before."""
import os
import shutil

D = os.path.expanduser("~/safestep/dev_v96")
SRC = os.path.expanduser("~/safestep/dev_v95")
OWN, PREV = os.path.basename(D), os.path.basename(SRC)

if not os.path.isdir(D):
    def _skip(d, names):
        if os.path.realpath(d) == os.path.realpath(os.path.join(SRC, "logs")):
            return names                                    # the previous build's run logs are not this build's
        return [n for n in names if n == "__pycache__" or n.endswith(".pyc")]
    shutil.copytree(SRC, D, symlinks=True, ignore=_skip)
for _f in ("detect_demo.py", "start.sh", os.path.join("tests", "run_tests.sh"), os.path.join("historical", "README.txt")):
    shutil.copy2(os.path.join(SRC, _f), os.path.join(D, _f))
os.makedirs(os.path.join(D, "historical", "docs"), exist_ok=True)
for _f in ("README_V95_REVIEW.md", "SHA256SUMS_v95.txt"):   # the previous build's documents: set aside
    if os.path.exists(os.path.join(D, _f)):
        shutil.move(os.path.join(D, _f), os.path.join(D, "historical", "docs", _f))


def edit(path, old, new, count=1):
    p = os.path.join(D, path)
    s = open(p).read()
    n = s.count(old)
    assert n == count, f"{path}: anchor found {n} times, expected {count}:\n{old[:160]}"
    open(p, "w").write(s.replace(old, new))


# =================================================================== names of the build (no behaviour)
edit("start.sh", "# SafeStep dev_v95 (NOT VALIDATED)", "# SafeStep dev_v96 (NOT VALIDATED)")
edit("start.sh", "L=$HOME/safestep/logs/v95_$(date", "L=$HOME/safestep/logs/v96_$(date")
edit(os.path.join("tests", "run_tests.sh"), "OUT=${2:-$HOME/safestep/checks/audit_v95/after}",
     "OUT=${2:-$HOME/safestep/checks/audit_v96/after}")
edit(os.path.join("historical", "README.txt"), "historical/ - NOT PART OF dev_v95", "historical/ - NOT PART OF dev_v96")
edit("detect_demo.py", 'VERSION_LABEL = ("SafeStep v9.5 DEV (v9.4 + hazard-layer attempt numbers, region coverage tied to its delivery; ',
     'VERSION_LABEL = ("SafeStep v9.6 DEV (v9.5 + cut reported by who ended the playback, started hazard warnings '
     'play to the end; hazard-layer attempt numbers, region coverage tied to its delivery; ')

# =================================================================== S: cut or completed - by who ended it
edit("detect_demo.py", '''        if rc == 0:
            return "completed"
        if ended_by_us or rc is None:
            return f"cut:{played:.2f}:{protect_eff:.2f}"
''', '''        # v9.6 S: WHO ended it decides, not the exit code. The real file player (paplay) exits 0 when it is stopped,
        # so a stopped clip used to be reported "completed" (2026-11-15 live: cut at 1.41 s of 2.28 s = "completed").
        if ended_by_us or rc is None:
            return f"cut:{played:.2f}:{protect_eff:.2f}"
        if rc == 0:
            return "completed"
''')

# =================================================================== K: a started hazard warning plays to the end
edit("detect_demo.py", '''                if time.monotonic() - invalid_since > 0.6 and played >= protect_eff:
                    self._cancel_current()
                    self.cut_short += 1''', '''                if (time.monotonic() - invalid_since > 0.6 and played >= protect_eff
                        and not getattr(still_valid, "finish_once_started", False)):       # v9.6 K
                    self._cancel_current()
                    self.cut_short += 1''')

edit("detect_demo.py", '''def hazard_priority(kind):''', '''def finish_once_started(still_valid):
    """v9.6 K: mark a validity test so that a playback that has STARTED is not cut when the test turns false.
    The test still decides whether a queued phrase is dropped before it starts."""
    still_valid.finish_once_started = True
    return still_valid


def hazard_priority(kind):''')

edit("detect_demo.py",
     '''                                    still_valid=lambda pid=hd["ptrack"]: hz.track_active(pid, time.monotonic()),''',
     '''                                    still_valid=finish_once_started(      # v9.6 K: once started, it is finished
                                        lambda pid=hd["ptrack"]: hz.track_active(pid, time.monotonic())),''')

print(f"{OWN}: built from {PREV}; cut status by who ended the playback, started hazard warnings play to the end")
