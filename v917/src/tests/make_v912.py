#!/usr/bin/env python3
"""Build dev_v912 (SafeStep v9.12) from dev_v911 (read only): ONE change in the depth layer, for the traced cause of
the small object ahead dropping out of the proposals (TRACE in STATUS_V911.md).

F floor   The floor plane is fitted afresh on every depth map. In the live rounds of 2026-11-15 the fit jumped between
          two states: the object ahead was proposed on the maps with a good fit (median residual 0.011, horizon row
          -0.15) and missing on the maps with a poor one (0.024, -0.30). Its estimated height (0.14-0.19) is just over
          the 0.10 minimum, so a tilted plane pushes it under.
          Now: while the camera has not moved (<= 8 px) the layer keeps the fits of the last 3 s and uses the one with
          the smallest residual, when it is clearly better (under 75 % of the current residual). Otherwise the current
          fit is used exactly as before. The history is dropped as soon as the camera moves.
NOT SHOWN ON REAL DATA: no footage exists of the camera position in which the dropout happened. On the one saved
recording (another camera position) the fit is steady and this change selects the current fit almost always.
It has to be measured in the physical session."""
import os
import shutil

D = os.path.expanduser("~/safestep/dev_v912")
SRC = os.path.expanduser("~/safestep/dev_v911")
OWN, PREV = os.path.basename(D), os.path.basename(SRC)

if not os.path.isdir(D):
    def _skip(d, names):
        if os.path.realpath(d) == os.path.realpath(os.path.join(SRC, "logs")):
            return names
        return [n for n in names if n == "__pycache__" or n.endswith(".pyc")]
    shutil.copytree(SRC, D, symlinks=True, ignore=_skip)
for _f in ("detect_demo.py", "obstacle_proposals.py", "start.sh", os.path.join("tests", "run_tests.sh"),
           os.path.join("historical", "README.txt")):
    shutil.copy2(os.path.join(SRC, _f), os.path.join(D, _f))


def edit(path, old, new, count=1):
    p = os.path.join(D, path)
    s = open(p).read()
    n = s.count(old)
    assert n == count, f"{path}: anchor found {n} times, expected {count}:\n{old[:160]}"
    open(p, "w").write(s.replace(old, new))


# =================================================================== names of the build (no behaviour)
edit("start.sh", "# SafeStep dev_v911 (NOT VALIDATED)", "# SafeStep dev_v912 (NOT VALIDATED)")
edit("start.sh", "L=$HOME/safestep/logs/v911_$(date", "L=$HOME/safestep/logs/v912_$(date")
edit(os.path.join("tests", "run_tests.sh"), "OUT=${2:-$HOME/safestep/checks/audit_v911/after}",
     "OUT=${2:-$HOME/safestep/checks/audit_v912/after}")
edit(os.path.join("historical", "README.txt"), "historical/ - NOT PART OF dev_v911", "historical/ - NOT PART OF dev_v912")
edit("detect_demo.py", 'VERSION_LABEL = ("SafeStep v9.11 DEV (v9.10 + in-path hysteresis in the hazard layer, ',
     'VERSION_LABEL = ("SafeStep v9.12 DEV (v9.11 + steadier floor plane while the camera is still; in-path hysteresis '
     'in the hazard layer, ')

# =================================================================== F: the steadiest recent floor fit
edit("obstacle_proposals.py", '''    def _grid(self, dh, dw):''', '''    def _steady_floor(self, coef, info, shift, keep_s=3.0, moved_px=8.0, better=0.75):
        """v9.12 F: while the camera stands still, use the best floor fit of the last keep_s seconds instead of the
        current one, if it is clearly better. shift = camera position of this depth map (None: no history, the
        current fit is used, exactly as before). Never invents a floor: only fits that passed fit_floor are kept."""
        import time as _t
        now = _t.monotonic()
        hist = getattr(self, "_fits", [])
        if shift is None:
            self._fits = []
            return coef, info
        hist = [f for f in hist if now - f[0] <= keep_s
                and abs(f[3][0] - shift[0]) + abs(f[3][1] - shift[1]) <= moved_px]
        hist.append((now, info["res_med"], [float(c) for c in coef], (float(shift[0]), float(shift[1])),
                     info.get("horizon_row_frac")))
        self._fits = hist[-40:]
        best = min(hist, key=lambda f: f[1])
        if best is not hist[-1] and best[1] < better * info["res_med"]:
            info = dict(info, floor_from=f"best of {len(hist)} fits in {keep_s:.0f} s", res_med_now=info["res_med"],
                        horizon_now=info.get("horizon_row_frac"), res_med=best[1], horizon_row_frac=best[4],
                        coef=best[2])
            import numpy as _np
            return _np.array(best[2], dtype=_np.float64), info
        return coef, info

    def _grid(self, dh, dw):''')
edit("obstacle_proposals.py", '''    def propose(self, depth, floor_mask, region, frame_w, frame_h):''',
     '''    def propose(self, depth, floor_mask, region, frame_w, frame_h, shift=None):''')
edit("obstacle_proposals.py", '''        coef, info = self.fit_floor(depth, floor_mask)
        if coef is None:
            return [], info
        h = self.height_map(depth, coef)''', '''        coef, info = self.fit_floor(depth, floor_mask)
        if coef is None:
            return [], info
        coef, info = self._steady_floor(coef, info, shift)                                # v9.12 F
        h = self.height_map(depth, coef)''')
edit("obstacle_proposals.py", '''                    self._pickle.dump((dep, fm, self.region, self.W, self.H), self.proc.stdin, protocol=4)''',
     '''                    self._pickle.dump((dep, fm, self.region, self.W, self.H, df.shift), self.proc.stdin, protocol=4)''')
edit("obstacle_proposals.py", '''                    props, info = self.P.propose(dep, fm, self.region, self.W, self.H)''',
     '''                    props, info = self.P.propose(dep, fm, self.region, self.W, self.H, df.shift)''')

print(f"{OWN}: built from {PREV}; steadier floor plane while the camera is still")
