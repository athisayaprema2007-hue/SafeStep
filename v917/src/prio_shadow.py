#!/usr/bin/env python3
"""v7.8 DEV: relative-depth prioritisation in SHADOW mode (2026-11-14).

SafeStep announces one object at a time. When several in-path objects qualify on the same frame, ObstacleFilter
picks one with max(corridor coverage, box base). This module is called at that single point. It computes a
ONE-SAMPLE camera-axis depth per candidate (no 3-sample history, so first warnings never wait) and PROPOSES:
  - the nearest candidate, if every candidate has a usable sample AND the existing choice is more than `band`
    (tentative 15 %) farther than the nearest one;
  - otherwise the existing choice (unknown / stale / moving depth, too few pixels, or within the band).
Live (shadow) it ALWAYS returns None -> the existing choice is announced; it only logs. `apply=True` is for
replays only (counterfactual check of starvation and ordering).
Only RELATIVE order is used: the tape check (2026-11-14) showed metres read 1.4-1.9x too far on this camera.
The band is a tentative setting, not a proven safety margin. A failure here never affects warnings."""
import json
import time

import depth_est as de


class PrioShadow:
    def __init__(self, depth, frame_w, frame_h, log_path=None, band=0.15, max_age_s=0.6, max_shift_px=40.0,
                 apply=False, clock=time.monotonic, wall=None):
        self.depth, self.W, self.H = depth, frame_w, frame_h
        self.band, self.max_age, self.max_shift, self.apply = band, max_age_s, max_shift_px, apply
        self.clock = clock
        self.wall = wall or (lambda: time.strftime("%H:%M:%S"))
        self.log = open(log_path, "w", buffering=1) if log_path else None
        self.now = self.cum = self.lab = None
        self._fm_seq, self._fm = -1, None
        self.n_calls = self.n_multi = self.n_diff = self.n_errors = 0
        self.reasons = {}
        self.followup_s = 1.5          # after a contested choice: re-rank the same objects on each new depth map
        self._fu = None                # (until, [track objects], existing id, proposed id, last depth seq)

    def set_frame(self, now, cum_x, cum_y, lab):
        self.now, self.cum, self.lab = now, (cum_x, cum_y), lab
        if self._fu is not None:
            try:
                self._followup()
            except Exception as e:                  # logging only; never affects warnings
                self.n_errors += 1
                self._fu = None
                if self.log:
                    self.log.write(json.dumps({"wall": self.wall(), "error": "followup " + repr(e)}) + "\n")

    def _followup(self):
        until, tracks, ex, pr, seq = self._fu
        if self.now > until:
            self._fu = None
            return
        df = self.depth.latest() if self.depth.health(self.now) == "ok" else None
        if df is None or df.seq == seq:
            return
        self._fu = (until, tracks, ex, pr, df.seq)
        rows = []
        for c in tracks:
            z, why, age, moved = self.sample(c.box)
            rows.append({"id": c.id, "box": [int(v) for v in c.box], "z1": None if z is None else round(z, 3),
                         "why": why, "age": None if age is None else round(age, 3)})
        known = [r for r in rows if r["z1"] is not None]
        order = [r["id"] for r in sorted(known, key=lambda r: r["z1"])] if len(known) == len(rows) else None
        if self.log:
            self.log.write(json.dumps({"wall": self.wall(), "t": round(self.now, 3), "followup": True,
                                       "existing": ex, "proposed": pr, "depth_seq": df.seq,
                                       "order_near_to_far": order, "cands": rows}) + "\n")

    def sample(self, box):
        """One-sample depth for a box in the current frame -> (z or None, why, age_s, moved_px)."""
        st = self.depth.health(self.now)
        if st != "ok":
            return None, f"depth {st}", None, None
        df = self.depth.latest()
        if df is None:
            return None, "no depth map yet", None, None
        age = self.now - df.t_cap
        ddx, ddy = self.cum[0] - df.shift[0], self.cum[1] - df.shift[1]
        moved = abs(ddx) + abs(ddy)
        if age > self.max_age:
            return None, "stale", age, moved
        if moved > self.max_shift:
            return None, "camera moved", age, moved
        if df.seq != self._fm_seq:
            self._fm_seq = df.seq
            self._fm = de.floor_mask_for(self.lab, df.depth.shape[1], df.depth.shape[0])
        z, info = de.object_depth(df.depth, de.shift_box(box, ddx, ddy), self.W, self.H, self._fm)
        return z, ("ok" if z is not None else info.get("why", "no estimate")), age, moved

    def choose(self, candidates, default, coverage, now):
        """Called by ObstacleFilter at the selection point. Returns the track to announce in apply mode, None in
        shadow mode (= keep the existing choice). Never raises."""
        try:
            return self._choose(candidates, default, coverage, now)
        except Exception as e:                      # never let shadow logic touch warnings
            self.n_errors += 1
            if self.log:
                self.log.write(json.dumps({"wall": self.wall(), "t": round(now, 3), "error": repr(e)}) + "\n")
            return None

    def _choose(self, candidates, default, coverage, now):
        self.n_calls += 1
        if len(candidates) < 2:
            return None
        self.n_multi += 1
        rows, zs = [], {}
        for c in candidates:
            z, why, age, moved = self.sample(c.box)
            zs[c.id] = z
            rows.append({"id": c.id, "label": getattr(c, "label", None), "cls": int(c.cls),
                         "box": [int(v) for v in c.box], "cov": round(coverage(c), 3), "base": int(c.box[3]),
                         "z1": None if z is None else round(z, 3), "why": why,
                         "age": None if age is None else round(age, 3),
                         "moved": None if moved is None else round(moved, 1)})
        unknown = [r for r in rows if r["z1"] is None]
        if unknown:
            prop, reason = default, "unknown depth: " + ", ".join(f"#{r['id']} {r['why']}" for r in unknown)
            key = "unknown:" + unknown[0]["why"]
        else:
            nearest = min(candidates, key=lambda c: zs[c.id])
            if nearest.id == default.id:
                prop, reason, key = default, "existing choice is also the nearest", "same"
            elif zs[default.id] <= zs[nearest.id] * (1.0 + self.band):
                prop, reason, key = default, (f"within band: #{default.id} {zs[default.id]:.2f} vs nearest "
                                              f"#{nearest.id} {zs[nearest.id]:.2f}"), "within band"
            else:
                prop, key = nearest, "nearer"
                reason = (f"#{nearest.id} nearer by {zs[default.id] / zs[nearest.id] - 1:.0%} "
                          f"({zs[nearest.id]:.2f} vs {zs[default.id]:.2f}, relative only)")
        self.reasons[key] = self.reasons.get(key, 0) + 1
        diff = prop.id != default.id
        df0 = self.depth.latest() if self.depth.health(self.now) == "ok" else None
        self._fu = (now + self.followup_s, list(candidates), default.id, prop.id,
                    df0.seq if df0 is not None else -1)
        self.n_diff += diff
        if self.log:
            self.log.write(json.dumps({"wall": self.wall(), "t": round(now, 3), "existing": default.id,
                                       "proposed": prop.id, "differs": diff, "applied": self.apply and diff,
                                       "reason": reason, "band": self.band, "cands": rows}) + "\n")
        return prop if self.apply else None

    def summary(self):
        return (f"prio shadow: {self.n_calls} selections, {self.n_multi} with >= 2 candidates, proposal differs "
                f"{self.n_diff}, errors {self.n_errors}; " + ", ".join(f"{k} {v}" for k, v in
                                                                      sorted(self.reasons.items())))
