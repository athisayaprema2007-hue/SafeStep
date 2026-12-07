#!/usr/bin/env python3
"""Build dev_v98 from dev_v97 (read only): the speech failure found in the live check of v9.7 (2026-11-15, round B).
No feature, no detection threshold, no change to when a warning is decided while the voice is on. Rebuildable.

U unmute   when the voice comes back, hazards decided while it was off are evaluated afresh. That step looked only at
           LIVE identities. A hazard whose track was in the revival cache at that instant (live: tracks of still
           objects die and revive every 1-2 s) came back a moment later still marked "unspoken" = treated as warned,
           and was never spoken (owner: "No, not again"). Now the step also covers identities in the revival cache."""
import os
import shutil

D = os.path.expanduser("~/safestep/dev_v98")
SRC = os.path.expanduser("~/safestep/dev_v97")
OWN, PREV = os.path.basename(D), os.path.basename(SRC)

if not os.path.isdir(D):
    def _skip(d, names):
        if os.path.realpath(d) == os.path.realpath(os.path.join(SRC, "logs")):
            return names
        return [n for n in names if n == "__pycache__" or n.endswith(".pyc")]
    shutil.copytree(SRC, D, symlinks=True, ignore=_skip)
for _f in ("detect_demo.py", "hazard_layer.py", "start.sh", os.path.join("tests", "run_tests.sh"),
           os.path.join("historical", "README.txt")):
    shutil.copy2(os.path.join(SRC, _f), os.path.join(D, _f))
os.makedirs(os.path.join(D, "historical", "docs"), exist_ok=True)
for _f in ("README_V97_REVIEW.md", "SHA256SUMS_v97.txt"):
    if os.path.exists(os.path.join(D, _f)):
        shutil.move(os.path.join(D, _f), os.path.join(D, "historical", "docs", _f))


def edit(path, old, new, count=1):
    p = os.path.join(D, path)
    s = open(p).read()
    n = s.count(old)
    assert n == count, f"{path}: anchor found {n} times, expected {count}:\n{old[:160]}"
    open(p, "w").write(s.replace(old, new))


# =================================================================== names of the build (no behaviour)
edit("start.sh", "# SafeStep dev_v97 (NOT VALIDATED)", "# SafeStep dev_v98 (NOT VALIDATED)")
edit("start.sh", "L=$HOME/safestep/logs/v97_$(date", "L=$HOME/safestep/logs/v98_$(date")
edit(os.path.join("tests", "run_tests.sh"), "OUT=${2:-$HOME/safestep/checks/audit_v97/after}",
     "OUT=${2:-$HOME/safestep/checks/audit_v98/after}")
edit(os.path.join("historical", "README.txt"), "historical/ - NOT PART OF dev_v97", "historical/ - NOT PART OF dev_v98")
edit("detect_demo.py", 'VERSION_LABEL = ("SafeStep v9.7 DEV (v9.6 + a playing obstacle warning is finished before an equal-priority one; ',
     'VERSION_LABEL = ("SafeStep v9.8 DEV (v9.7 + hazards decided while muted are re-evaluated at unmute also from the '
     'revival cache; a playing obstacle warning is finished before an equal-priority one; ')

# =================================================================== U: unmute also covers the revival cache
edit("hazard_layer.py", '''            n = 0
            for t in self.tracks:
                if t.warned is not None and str(t.warned[2]).startswith("unspoken"):
                    b = getattr(t, "warned_before", None)
                    t.warned = None if (b is None or str(b[2]).startswith("unspoken")) else b
                    t.defer_since = None                     # v9.3 R3
                    n += 1
            self._write({"kind": "reevaluate_after_unmute", "tracks": n}, now)''',
     '''            n, n_cache = 0, 0
            # v9.8 U: live identities AND those waiting in the revival cache. A track that is in the cache at this
            # instant comes back with its state; left "unspoken" it would count as warned and never be spoken
            # (2026-11-15 live: "reevaluate_after_unmute tracks 0", the muted warning was not said again).
            for t in list(self.tracks) + [dd[0] for dd in self.dead]:
                if t.warned is not None and str(t.warned[2]).startswith("unspoken"):
                    b = getattr(t, "warned_before", None)
                    t.warned = None if (b is None or str(b[2]).startswith("unspoken")) else b
                    t.defer_since = None                     # v9.3 R3
                    if t in self.tracks:
                        n += 1
                    else:
                        n_cache += 1
            self._write({"kind": "reevaluate_after_unmute", "tracks": n, "in_revival_cache": n_cache}, now)''')

# =================================================================== M: mute is not a failed delivery attempt
# Live 2026-11-15 round B: the existing filter's warning came 10.4 s after unmute. Cause: every undone alert counted
# towards "3 undelivered attempts -> wait 10 s", also the withdrawals caused by the voice being off (re-evaluation at
# unmute, twice, and the queue cleared by mute). Owner 2026-11-15: include the fix. A withdrawal reported while the
# voice is off no longer counts and sets no wait; real playback failures count as before.
edit("detect_demo.py", '''    def delivery(self, tid, status, now, min_s=1.0, attempt=None):''',
     '''    def delivery(self, tid, status, now, min_s=1.0, attempt=None, voice_off=False):''')
edit("detect_demo.py", '''        return self.undo_alert(tid, now, status)

    def undo_alert(self, tid, now, why):''', '''        return self.undo_alert(tid, now, status, voice_off=voice_off)

    def undo_alert(self, tid, now, why, voice_off=False):''')
edit("detect_demo.py", '''        self._undeliv[tid] = self._undeliv.get(tid, 0) + 1      # (Track has __slots__: kept here, by track id)
        self._retry[tid] = now + (10.0 if self._undeliv[tid] >= 3 else 0.0)''',
     '''        if voice_off:
            # v9.8 M: withdrawn because the voice was off (mute), not because playback failed: no count, no wait
            self._retry[tid] = now
        else:
            self._undeliv[tid] = self._undeliv.get(tid, 0) + 1      # (Track has __slots__: kept here, by track id)
            self._retry[tid] = now + (10.0 if self._undeliv[tid] >= 3 else 0.0)''')
edit("detect_demo.py", '''                if self.undo_alert(tid, now, "unspoken while the voice was off"):''',
     '''                if self.undo_alert(tid, now, "unspoken while the voice was off", voice_off=True):     # v9.8 M''')
edit("detect_demo.py", '''            a_res = flt.delivery(a_tid, a_st, mono, attempt=a_att)''',
     '''            a_res = flt.delivery(a_tid, a_st, mono, attempt=a_att,
                                 voice_off=not (speaker.enabled and not speaker.muted))      # v9.8 M''')

print(f"{OWN}: built from {PREV}; unmute re-evaluation also covers the revival cache; mute is not a failed attempt")
