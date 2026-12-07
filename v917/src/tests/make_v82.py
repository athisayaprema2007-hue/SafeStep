#!/usr/bin/env python3
"""Build v8.2 hazard_layer.py from the v8.0 one: perception identity separated from warning memory.
v8.1's exceptions (narrow rule, growth alerts, memory drop) are NOT carried over."""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
s = open(os.path.join(HERE, "..", "v80", "hazard_layer.py"), encoding="utf-8").read()


def rep(a, b, n=1):
    global s
    assert s.count(a) == n, (s.count(a), a[:80])
    s = s.replace(a, b)


rep('"""v8.0 DEV: ongoing-hazard layer in SHADOW mode', '"""v8.2 DEV: ongoing-hazard layer in SHADOW mode')
rep('All distances are RELATIVE model values (metric depth failed the tape check). Thresholds are TENTATIVE."""',
    '''All distances are RELATIVE model values (metric depth failed the tape check). Thresholds are TENTATIVE.

v8.2 (2026-11-15): PERCEPTION IDENTITY is separated from WARNING MEMORY.
- Identity: an obstruction is identified by its FOOT POINT (base centre, camera-motion compensated) and its relative
  depth, not by its outline. A changing outline (depth-map flicker, a region splitting or merging) must not create
  a new obstacle. Per depth map, pieces are assigned one-to-one to tracks by foot distance + depth ratio. A piece
  left over is, in this order:
    merged view : its box spans the foot points of >= 2 live tracks at similar depth -> those tracks stay alive,
                  no update, no new identity;
    part of T   : its foot lies inside the current extent of live track T at similar depth -> T stays alive;
    revival     : a track that died <= revive_s ago, at the same foot/depth, with <= revive_px of camera motion
                  since -> the SAME identity comes back (its warning state with it);
    new         : otherwise. The log records the nearest candidate and why it did not match.
- Warning memory: the warned flag lives on the track identity only. The v8.0 place memory (box overlap with
  remembered boxes) is removed: it silenced a new object (bag 56 s late) and could not tell fragments from
  new objects. Hidden for longer than revive_s, or after a large camera move, an obstruction gets a new identity:
  a possible REPEAT (logged), never a silenced new object.
- Growth-triggered alerts: none (disabled while identity is rebuilt). Narrow hazards: UNRESOLVED (the in-path rule
  is still the filter's 25 %-width rule; "free space on both sides" is only a hypothesis).
Identity log (idlog_path): one line per depth map with every assignment and its reason, plus birth/death/revival
events."""''')
rep('''                 match_z=0.25, memory_s=60.0, still_px=80.0, path_test=None, mem_overlap=0.5, mem_z=0.30,
                 wall=None):''', '''                 match_z=0.25, memory_s=60.0, still_px=80.0, path_test=None, mem_overlap=0.5, mem_z=0.30,
                 gate_px=35.0, gate_wfrac=0.5, gate_z=0.20, merge_z=0.30, part_z=0.25, revive_s=10.0,
                 revive_px=80.0, idlog_path=None, wall=None):''')
rep('''        self.n_path_rejected = 0''', '''        self.n_path_rejected = 0
        self.gate_px, self.gate_wfrac, self.gate_z = gate_px, gate_wfrac, gate_z
        self.merge_z, self.part_z, self.revive_s, self.revive_px = merge_z, part_z, revive_s, revive_px
        self.dead = []                     # (track, t_death, camera motion since death)
        self.idlog = open(idlog_path, "w", buffering=1) if idlog_path else None
        self.ids = {"assigned": 0, "merged_view": 0, "part_of": 0, "revived": 0, "born": 0, "died": 0}''')
rep('''                  "frames": 0, "remembered": 0, "swallow_kept_apart": 0, "errors": 0}''',
    '''                  "frames": 0, "revived": 0, "swallow_kept_apart": 0, "errors": 0}''')
# camera motion bookkeeping for dead tracks; no place memory any more
rep('''        for m in self.memory:
            if moved > 2.0:
                m["moved"] += moved
        self.memory = [m for m in self.memory if now - m["t"] <= self.memory_s or m["moved"] < self.still_px]''',
    '''        if moved > 2.0:
            for dd in self.dead:
                dd[2] += moved
        self.dead = [dd for dd in self.dead if now - dd[1] <= self.revive_s]''')
rep('''        self.tracks = [t for t in self.tracks if now - t.last_t <= self.max_miss_s]''',
    '''        for t in [t for t in self.tracks if now - t.last_t > self.max_miss_s]:
            self.dead.append([t, now, 0.0])
            self.ids["died"] += 1
            self._idw({"event": "died", "track": t.id, "warned": t.warned is not None, "z": round(t.z_now(), 2),
                       "foot": [int(v) for v in self._foot(t.box_now(cum))]}, now)
        self.tracks = [t for t in self.tracks if now - t.last_t <= self.max_miss_s]''')
rep('''                    self._remember(t, cum, now)
                    self._write({"kind": "covered_by_baseline"''', '''                    self._write({"kind": "covered_by_baseline"''')
rep('''                t.warned = (now, t.z_now(), "baseline earlier")
                self._remember(t, cum, now)''', '''                t.warned = (now, t.z_now(), "baseline earlier")''')
rep('''        self._remember(t, cum, now)
        d = {"kind": kind''', '''        d = {"kind": kind''')
# replace association + memory inheritance with the identity tracker
a = s.index("    def _associate(self, props, latest, now):")
b = s.index("    def _say(self, kind, t, cum, now, reason):")
s = s[:a] + '''    @staticmethod
    def _foot(box):
        return (0.5 * (box[0] + box[2]), box[3])

    def _gate(self, p, t, cum):
        """(ok, score, du, dz): foot-point distance and depth ratio between a piece and a track."""
        tb = t.box_now(cum)
        fp, ft = self._foot(p["box"]), self._foot(tb)
        du = abs(fp[0] - ft[0])
        dz = abs(p["z"] - t.z_now()) / max(1e-3, t.z_now())
        g = max(self.gate_px, self.gate_wfrac * (tb[2] - tb[0]))
        return du <= g and dz <= self.gate_z, du / g + dz / self.gate_z, du, dz

    def _associate(self, props, latest, now):
        """Perception identity (no warning logic here): see the module notes."""
        cum = latest["shift"]
        rows = []
        pairs = []
        # merged views FIRST: a piece spanning the foot points of >= 2 live tracks at similar depth, clearly wider than
        # each of them, is a merged outline. It keeps those tracks alive but updates none of them (otherwise the
        # merged box/depth would overwrite one track's geometry).
        merged = {}
        for i, p in enumerate(props):
            spans = [t for t in self.tracks if p["box"][0] <= self._foot(t.box_now(cum))[0] <= p["box"][2]
                     and abs(p["z"] - t.z_now()) / max(1e-3, t.z_now()) <= self.merge_z]
            def xcov(t):                       # share of the track's x-extent covered by the piece
                tb = t.box_now(cum)
                return max(0.0, min(p["box"][2], tb[2]) - max(p["box"][0], tb[0])) / max(1.0, tb[2] - tb[0])
            # a merged outline's median depth lies between its members and matches none of them; a piece that matches
            # one track's depth closely is that track (e.g. the door's own piece, which also covers the stool in front)
            close = min(abs(p["z"] - t.z_now()) / max(1e-3, t.z_now()) for t in spans) if spans else 1.0
            if len(spans) >= 2 and all(xcov(t) >= 0.7 for t in spans) and close >= 0.05:
                merged[i] = spans
        for i, p in enumerate(props):
            if i in merged:
                continue
            for t in self.tracks:
                ok, sc, du, dz = self._gate(p, t, cum)
                if ok:
                    pairs.append((sc, i, t))
        used, matched = set(), {}
        for sc, i, t in sorted(pairs, key=lambda x: x[0]):
            if i in used or t.id in matched:
                continue
            used.add(i)
            matched[t.id] = i
        alive_seen = set(matched)
        for i, p in enumerate(props):
            fp = self._foot(p["box"])
            if i in used:
                tid = next(k for k, v in matched.items() if v == i)
                rows.append({"piece": [int(v) for v in p["box"]], "z": round(p["z"], 2), "to": tid,
                             "why": "assigned (foot + depth)"})
                self.ids["assigned"] += 1
                continue
            # merged view of >= 2 live tracks?
            spans = merged.get(i, [])
            if len(spans) >= 2:
                for t in spans:
                    alive_seen.add(t.id)
                    t.last_t = now
                rows.append({"piece": [int(v) for v in p["box"]], "z": round(p["z"], 2),
                             "to": [t.id for t in spans], "why": "merged view: spans the foot points of these tracks"})
                self.ids["merged_view"] += 1
                used.add(i)
                continue
            part = [t for t in self.tracks if t.box_now(cum)[0] <= fp[0] <= t.box_now(cum)[2]
                    and abs(p["z"] - t.z_now()) / max(1e-3, t.z_now()) <= self.part_z]
            if part:
                t = min(part, key=lambda t: abs(p["z"] - t.z_now()))
                alive_seen.add(t.id)
                t.last_t = now
                rows.append({"piece": [int(v) for v in p["box"]], "z": round(p["z"], 2), "to": t.id,
                             "why": "part of a live track (foot inside its extent, similar depth)"})
                self.ids["part_of"] += 1
                used.add(i)
                continue
            # revival of a recently dead identity (same foot / depth, camera nearly still since)
            best, why_not = None, []
            for dd in self.dead:
                t, t_d, mv = dd
                ok, sc, du, dz = self._gate(p, t, cum)
                if ok and mv <= self.revive_px:
                    if best is None or sc < best[0]:
                        best = (sc, dd)
                else:
                    why_not.append({"track": t.id, "du": int(du), "dz": round(dz, 2), "moved": int(mv),
                                    "dead_s": round(now - t_d, 1)})
            if best is not None:
                t = best[1][0]
                self.dead.remove(best[1])
                self.tracks.append(t)
                alive_seen.add(t.id)
                matched[t.id] = i
                used.add(i)
                self.ids["revived"] += 1
                self.n["revived"] += 1
                rows.append({"piece": [int(v) for v in p["box"]], "z": round(p["z"], 2), "to": t.id,
                             "why": f"revived after {now - best[1][1]:.1f} s (same foot/depth, camera still)"})
                continue
            # nearest live candidate, for the log
            near = None
            for t in self.tracks:
                ok, sc, du, dz = self._gate(p, t, cum)
                if near is None or sc < near["score"]:
                    near = {"track": t.id, "du": int(du), "dz": round(dz, 2), "score": round(sc, 2)}
            rows.append({"piece": [int(v) for v in p["box"]], "z": round(p["z"], 2), "to": "NEW",
                         "why": "no live or recently dead identity within the foot/depth gate",
                         "nearest_live": near, "dead_not_matched": why_not[:3]})
        # update matched tracks (foot/box/depth), mark the rest unseen
        for t in self.tracks:
            if t.id in matched:
                p = props[matched[t.id]]
                prev = t.z_now()
                t.box, t.ref = list(p["box"]), tuple(cum)
                t.z.append((latest["seq"], p["z"]))
                t.z = t.z[-8:]
                t.seen.append(True)
                t.last_t, t.hits = now, t.hits + 1
                if t.warned is not None and p["z"] <= self.urgent_ratio * t.warned[1] and p["z"] <= prev * 1.05:
                    t.urgent_streak += 1
                else:
                    t.urgent_streak = 0
            else:
                t.seen.append(t.id in alive_seen)          # seen as part / merged view: alive, not a new shape
                t.urgent_streak = 0
            t.seen = t.seen[-self.window:]
            if t.confirmed_t is None and sum(t.seen) >= self.need:
                t.confirmed_t = now
        for i, p in enumerate(props):
            if i not in used:
                t = PTrack(p, cum, latest["seq"], now)
                self.tracks.append(t)
                self.ids["born"] += 1
                for r in rows:
                    if r["to"] == "NEW" and r["piece"] == [int(v) for v in p["box"]]:
                        r["to"] = f"NEW T{t.id}"
                if self.need <= 1:
                    t.confirmed_t = now
        self._idw({"seq": latest["seq"], "assign": rows}, now)

    def _idw(self, d, now):
        if self.idlog:
            self.idlog.write(json.dumps(dict({"wall": self.wall(), "t": round(now, 3)}, **d)) + "\\n")

''' + s[b:]
rep('''    def summary(self):
        return ("hazard shadow: " + ", ".join(f"{k} {v}" for k, v in self.n.items())
                + f", proposals outside the filter's in-path rule {self.n_path_rejected}")''',
    '''    def summary(self):
        return ("hazard shadow: " + ", ".join(f"{k} {v}" for k, v in self.n.items())
                + f", proposals outside the filter's in-path rule {self.n_path_rejected}; identity "
                + ", ".join(f"{k} {v}" for k, v in self.ids.items()))''')
rep('''    def close(self):
        if self.log:
            self.log.close()''', '''    def close(self):
        if self.log:
            self.log.close()
        if self.idlog:
            self.idlog.close()''')
# --- in-path rule (v8.2b): ONE geometric rule replaces the blanket 25 %-width rejection -----------------------------
# in path = the filter's own rule (base centre inside and >= 25 % of the corridor width, or >= 60 %)
#        OR the base centre lies in the CENTRAL part (central_frac) of the corridor width at its base row,
#           whatever the object's width (pole, post, chair leg, walking stick).
# Objects hugging the corridor edges (drawer / bed sides inside the trapezoid) still need the filter's rule.
# Stability comes from the identity tracker's normal confirmation; there is no narrow-specific exception.
# Known limit: a narrow upright thing in the middle of the path far away (a pole, or a door-frame edge at the end of
# the walkway) is treated as an obstruction; this rule cannot tell them apart ("free space on both sides" is only a
# hypothesis, not used).
rep('''                 revive_px=80.0, idlog_path=None, wall=None):''', '''                 revive_px=80.0, idlog_path=None, corridor=None, min_overlap=0.25, min_height_frac=0.08,
                 central_frac=0.60, wall=None):''')
rep('''        self.dead = []                     # (track, t_death, camera motion since death)''',
    '''        self.dead = []                     # (track, t_death, camera motion since death)
        self.corridor, self.min_overlap, self.min_height_frac, self.central_frac = (corridor, min_overlap,
                                                                                    min_height_frac, central_frac)
        self.n_central_kept = 0''')
rep('''            props = [p for p in latest["props"] if p["in_path"]]
            if self.path_test is not None:''', '''            props = [p for p in latest["props"] if p["in_path"]]
            if self.corridor is not None:
                keep = [p for p in props if self.in_path(p["box"])]
                self.n_path_rejected += len(props) - len(keep)
                props = keep
            elif self.path_test is not None:''')
rep('''    @staticmethod
    def _foot(box):''', '''    def in_path(self, box):
        c = self.corridor
        if c.assess(box, self.min_overlap, self.min_height_frac)[0]:
            return True
        x1, y1, x2, y2 = box
        if (y2 - y1) < self.min_height_frac * self.H or y2 < c.y_top:
            return False
        left, right = c.span_at(y2)
        m = 0.5 * (1.0 - self.central_frac) * (right - left)
        if left + m <= 0.5 * (x1 + x2) <= right - m:
            self.n_central_kept += 1
            return True
        return False

    @staticmethod
    def _foot(box):''')
# --- integration hooks (RC) ----------------------------------------------------------------------------------------
# one speech gap across sources: a baseline warning counts as "spoken" for the global gap
rep('''        baseline_alerted = {b["id"] for b in baseline if b["alerted"]}''',
    '''        if alert is not None:
            self.last_say = now                 # one speech gap across sources (no warning right on top of another)
        baseline_alerted = {b["id"] for b in baseline if b["alerted"]}''')
rep('''    def in_path(self, box):''', '''    def track_active(self, tid, now=None, recent_s=0.8):
        """For a queued spoken warning: is this obstruction still being seen (else drop the stale phrase)?"""
        for t in self.tracks:
            if t.id == tid:
                return now is None or now - t.last_t <= recent_s
        return False

    def state_objects(self, frame_w, now):
        """Unnamed obstructions for the buddy's scene answers: confirmed, in path, seen within 0.8 s, NOT linked to a
        filter track (those are already in the state with their names). Nothing when the layer is unavailable."""
        if self.state != "ok":
            return []
        out = []
        for t in sorted(self.tracks, key=lambda t: t.z_now()):
            if t.confirmed_t is None or t.link is not None or now - t.last_t > 0.8:
                continue
            b = t.box
            cx = (b[0] + b[2]) / 2 / frame_w
            out.append({"name": None, "label_raw": "unnamed (depth geometry)",
                        "pos": "left" if cx < 1 / 3 else ("right" if cx > 2 / 3 else "ahead"),
                        "in_path": True, "alerted": t.warned is not None, "source": "depth"})
        return out

    def in_path(self, box):''')
# --- robust track state (RC): identity is gated on the MEDIAN of the last 5 matched foot points / depths ------------
# Confirmed cause (seg S1, 22:02:41-22:03:07): a person walking beside the stool took over the stool's track whenever
# the stool's own piece was missing or merged for one map (gate = half the stool's width); the track then drifted onto
# the person, died there, and the stool was "born" again (9 births in 45 s). With a median state one swapped
# observation cannot move a track, and the gate is tighter (a third of the width).
rep('''        self.grow_streak = 0

    def box_now''', '''        self.grow_streak = 0
        self.feet = [(0.5 * (p["box"][0] + p["box"][2]), p["box"][3], tuple(cum))]   # matched foot points (+ ref)

    def foot_med(self, cum):
        xs = sorted(f[0] + cum[0] - f[2][0] for f in self.feet[-5:])
        ys = sorted(f[1] + cum[1] - f[2][1] for f in self.feet[-5:])
        return xs[len(xs) // 2], ys[len(ys) // 2]

    def z_med(self):
        zs = sorted(z for _, z in self.z[-5:])
        return zs[len(zs) // 2]

    def box_now''') if "self.grow_streak = 0\n\n    def box_now" in s else None
rep('''        self.urgent_streak = 0

    def box_now''', '''        self.urgent_streak = 0
        self.feet = [(0.5 * (p["box"][0] + p["box"][2]), p["box"][3], tuple(cum))]   # matched foot points (+ ref)

    def foot_med(self, cum):
        xs = sorted(f[0] + cum[0] - f[2][0] for f in self.feet[-5:])
        ys = sorted(f[1] + cum[1] - f[2][1] for f in self.feet[-5:])
        return xs[len(xs) // 2], ys[len(ys) // 2]

    def z_med(self):
        zs = sorted(z for _, z in self.z[-5:])
        return zs[len(zs) // 2]

    def box_now''')
rep('''                 gate_px=35.0, gate_wfrac=0.5, gate_z=0.20,''', '''                 gate_px=35.0, gate_wfrac=0.35, gate_z=0.20,''')
rep('''        tb = t.box_now(cum)
        fp, ft = self._foot(p["box"]), self._foot(tb)
        du = abs(fp[0] - ft[0])
        dz = abs(p["z"] - t.z_now()) / max(1e-3, t.z_now())''', '''        tb = t.box_now(cum)
        fp, ft = self._foot(p["box"]), t.foot_med(cum)
        du = abs(fp[0] - ft[0])
        dz = abs(p["z"] - t.z_med()) / max(1e-3, t.z_med())''')
rep('''                t.box, t.ref = list(p["box"]), tuple(cum)
                t.z.append((latest["seq"], p["z"]))
                t.z = t.z[-8:]
                t.seen.append(True)
                t.last_t, t.hits = now, t.hits + 1''', '''                t.box, t.ref = list(p["box"]), tuple(cum)
                t.z.append((latest["seq"], p["z"]))
                t.z = t.z[-8:]
                t.feet.append((0.5 * (p["box"][0] + p["box"][2]), p["box"][3], tuple(cum)))
                t.feet = t.feet[-8:]
                t.seen.append(True)
                t.last_t, t.hits = now, t.hits + 1''')
# --- occluder leaves / object revealed (RC) ---------------------------------------------------------------------
# Confirmed cause (seg S1 RC run, 22:03:34-37): a tall piece of the person standing beside the bag became T27 and was
# warned; when the person stepped away the bag, revealed at almost the same foot point and depth, inherited T27 and so
# its "warned" state -> no warning for the bag. Evidence used: the detector names PEOPLE reliably. A track whose pieces
# overlapped a detected person on >= 2 maps loses its identity as soon as its piece no longer overlaps any person: the
# person left, what is seen now is new. Also, "part of" only applies to a track of comparable size (area ratio <= 3,
# the same anti-swallow ratio as for filter regions), so a large region cannot absorb a small new object.
rep('''    def update(self, now, cum, frame_shift, baseline, alert, latest, depth_status):''',
    '''    def update(self, now, cum, frame_shift, baseline, alert, latest, depth_status):
        self._persons = [b["box"] for b in (baseline or []) if b.get("label") == "person"]''')
rep('''        self.feet = [(0.5 * (p["box"][0] + p["box"][2]), p["box"][3], tuple(cum))]   # matched foot points (+ ref)

    def foot_med''', '''        self.feet = [(0.5 * (p["box"][0] + p["box"][2]), p["box"][3], tuple(cum))]   # matched foot points (+ ref)
        self.person_maps = 0                             # depth maps on which this track overlapped a detected person

    def foot_med''')
rep('''        cum = latest["shift"]
        rows = []
        pairs = []
        # merged views FIRST''', '''        cum = latest["shift"]
        rows = []
        pairs = []
        persons = getattr(self, "_persons", [])

        def on_person(box):
            """The piece IS a person's body: mostly inside a detected person box AND spanning at least half of that
            box's height. A small object in front of a person (the stool with someone behind it) is not."""
            for pb in persons:
                ix = max(0.0, min(box[2], pb[2]) - max(box[0], pb[0]))
                iy = max(0.0, min(box[3], pb[3]) - max(box[1], pb[1]))
                if ix * iy >= 0.5 * _area(box) and (box[3] - box[1]) >= 0.5 * (pb[3] - pb[1]):
                    return True
            return False
        # merged views FIRST''')
rep('''            for t in self.tracks:
                ok, sc, du, dz = self._gate(p, t, cum)
                if ok:
                    pairs.append((sc, i, t))''', '''            p_on = on_person(p["box"])
            for t in self.tracks:
                ok, sc, du, dz = self._gate(p, t, cum)
                if ok and t.person_maps >= 2 and not p_on:
                    rows.append({"piece": [int(v) for v in p["box"]], "z": round(p["z"], 2), "to": None,
                                 "why": f"not T{t.id}: that track was a person, this piece is not on a person"})
                    continue
                if ok:
                    pairs.append((sc, i, t))''')
rep('''            part = [t for t in self.tracks if t.box_now(cum)[0] <= fp[0] <= t.box_now(cum)[2]
                    and abs(p["z"] - t.z_now()) / max(1e-3, t.z_now()) <= self.part_z]''',
    '''            part = [t for t in self.tracks if t.box_now(cum)[0] <= fp[0] <= t.box_now(cum)[2]
                    and abs(p["z"] - t.z_now()) / max(1e-3, t.z_now()) <= self.part_z
                    and _area(t.box_now(cum)) <= self.swallow_ratio * _area(p["box"])
                    and not (t.person_maps >= 2 and not on_person(p["box"]))]''')
rep('''                t.feet.append((0.5 * (p["box"][0] + p["box"][2]), p["box"][3], tuple(cum)))
                t.feet = t.feet[-8:]''', '''                t.feet.append((0.5 * (p["box"][0] + p["box"][2]), p["box"][3], tuple(cum)))
                t.feet = t.feet[-8:]
                t.person_maps = t.person_maps + 1 if on_person(p["box"]) else 0''')
rep('''            for dd in self.dead:
                t, t_d, mv = dd
                ok, sc, du, dz = self._gate(p, t, cum)
                if ok and mv <= self.revive_px:''', '''            for dd in self.dead:
                t, t_d, mv = dd
                ok, sc, du, dz = self._gate(p, t, cum)
                if ok and t.person_maps >= 2 and not on_person(p["box"]):
                    ok = False                           # a dead PERSON track is not revived by a non-person piece
                if ok and mv <= self.revive_px:''')
# --- stable links only (RC) ------------------------------------------------------------------------------------
# Confirmed cause (seg S1 RC debug, 22:02:41): for ONE frame the stool's box overlapped the person standing beside it
# enough to link to the person's filter track, which had just been warned -> the stool was marked "covered by an
# earlier baseline warning" for good and never warned. A track now inherits a filter warning only through a STABLE
# link (the same filter track on >= link_stable frames in a row) or, at the moment of the warning, a same-size
# match (IoU >= 0.3).
rep('''        for t in self.tracks:
            bx = t.box_now(cum)
            t.link, t.inside_region = None, None
            best = 0.0''', '''        for t in self.tracks:
            bx = t.box_now(cum)
            prev_link = t.link
            t.link, t.inside_region = None, None
            best, best_iou = 0.0, 0.0''')
rep('''                o = max(_iou(bx, b["box"]), min(c_p, c_b) if not big else 0.0, c_b if c_b >= 0.6 else 0.0)
                if o >= max(0.3, best):
                    best, t.link = o, b["id"]''', '''                o = max(_iou(bx, b["box"]), min(c_p, c_b) if not big else 0.0, c_b if c_b >= 0.6 else 0.0)
                if o >= max(0.3, best):
                    best, t.link, best_iou = o, b["id"], _iou(bx, b["box"])
            t.link_n = getattr(t, "link_n", 0) + 1 if (t.link is not None and t.link == prev_link) else (
                1 if t.link is not None else 0)
            t.link_iou = best_iou''')
rep('''            for t in self.tracks:
                if t.link == alert["id"] and t.warned is None:''', '''            for t in self.tracks:
                if t.link == alert["id"] and t.warned is None and (t.link_n >= self.link_stable or t.link_iou >= 0.3):''')
rep('''            if t.warned is None and t.link in baseline_alerted:''', '''            if t.warned is None and t.link in baseline_alerted and t.link_n >= self.link_stable:''')
rep('''        self.n_central_kept = 0''', '''        self.n_central_kept = 0
        self.link_stable = 10             # frames (~0.7 s at 15 fps) of the same link before a filter warning is inherited''')
# --- missing counted in fresh depth maps, not wall time (RC) -----------------------------------------------------
# Confirmed cause (seg S1 RC, scene B2: bag re-warned 7x, stool 5x in 35 s): tracks died after 1.2 s unseen, but in
# ~15 % of frames the layer was UNAVAILABLE (camera moved > 40 px since the depth map), so nothing could be associated
# and objects that could not have been seen were declared missing; once dead, accumulated camera motion blocked
# revival -> new identity -> new warning. A track now dies after miss_maps consecutive FRESH depth maps without it
# (time in which the layer could not look does not count), with a hard cap of max_unseen_s.
rep('''        self.ids = {"assigned": 0,''', '''        self.miss_maps_limit, self.max_unseen_s = 4, 10.0
        self.ids = {"assigned": 0,''')
rep('''        for t in [t for t in self.tracks if now - t.last_t > self.max_miss_s]:''',
    '''        def _dead(t):
            return getattr(t, "miss_maps", 0) >= self.miss_maps_limit or now - t.last_t > self.max_unseen_s
        for t in [t for t in self.tracks if _dead(t)]:''')
rep('''        self.tracks = [t for t in self.tracks if now - t.last_t <= self.max_miss_s]''',
    '''        self.tracks = [t for t in self.tracks if not _dead(t)]''')
rep('''            else:
                t.seen.append(t.id in alive_seen)          # seen as part / merged view: alive, not a new shape
                t.urgent_streak = 0''', '''            else:
                t.seen.append(t.id in alive_seen)          # seen as part / merged view: alive, not a new shape
                t.urgent_streak = 0
            t.miss_maps = 0 if (t.id in matched or t.id in alive_seen) else getattr(t, "miss_maps", 0) + 1''')
# --- duplicates with filter warnings (RC) ---------------------------------------------------------------------------
# With speech on, a failed identity link would let the filter warning and a NEW speak about the same object seconds
# apart. Before a NEW, a filter warning issued <= dup_s ago at the same place with a COMPARABLE box (area ratio <= 3,
# IoU >= 0.3) counts as covering it. The size condition keeps a large old region from silencing a new object.
rep('''        if alert is not None:
            self.last_say = now                 # one speech gap across sources (no warning right on top of another)''',
    '''        if alert is not None:
            self.last_say = now                 # one speech gap across sources (no warning right on top of another)
            self.recent_alerts.append((now, list(alert["box"]), alert.get("label")))
        self.recent_alerts = [a for a in self.recent_alerts if now - a[0] <= self.dup_s]''')
rep('''        self.link_stable = 10''', '''        self.recent_alerts, self.dup_s = [], 5.0
        self.link_stable = 10''')
rep('''            if now - self.last_say < self.global_gap:
                continue
            reason = (''', '''            if now - self.last_say < self.global_gap:
                continue
            bx = t.box_now(cum)
            dup = [a for a in self.recent_alerts
                   if max(_area(bx), _area(a[1])) / min(_area(bx), _area(a[1])) <= self.swallow_ratio
                   and _iou(bx, a[1]) >= 0.3]
            if dup:
                t.warned = (now, t.z_now(), "baseline same place")
                self.n["covered_by_baseline"] += 1
                self._write({"kind": "covered_by_baseline", "ptrack": t.id, "label": dup[0][2],
                             "why": "filter warning at the same place %.1f s ago" % (now - dup[0][0])}, now)
                continue
            reason = (''')
# --- (REVERTED 02:45) gate widening with time unseen + last-or-median depth: regressed the segments (stool 22 s,
#     bag final scene missed: wider gates let old identities absorb new objects). Kept out of the RC.
# # --- gate uncertainty grows with time unseen (RC) ----------------------------------------------------------------
# # Confirmed on the walk replay (RC: 0 URGENT vs 2 in v8.0, repeats 12 vs 7): while walking the layer is unavailable
# # in ~63 % of frames; at the next fresh depth map an approached object is clearly nearer / lower than at its last
# # observation, fails the fixed gate and is born again -> a repeat NEW instead of an URGENT on the same identity.
# # As in a Kalman filter, the gate widens with the time since the track was last observed.
# rep('''    def _gate(self, p, t, cum):
#         """(ok, score, du, dz): foot-point distance and depth ratio between a piece and a track."""
#         tb = t.box_now(cum)''', '''    def _gate(self, p, t, cum):
#         """(ok, score, du, dz): foot-point distance and depth ratio between a piece and a track. The gate widens
#         with the time since the track was last observed (depth +0.15/s, position +40 px/s, capped at 2 s)."""
#         tb = t.box_now(cum)
#         dt = min(2.0, max(0.0, getattr(self, "_now", t.last_t) - t.last_t))''')
# rep('''        g = max(self.gate_px, self.gate_wfrac * (tb[2] - tb[0]))
#         return du <= g and dz <= self.gate_z, du / g + dz / self.gate_z, du, dz''',
#     '''        # depth: the closer of the median and the LAST sample (median alone lags a real approach; the foot-point
#         # median still protects against one-off swaps)
#         dz = min(dz, abs(p["z"] - t.z_now()) / max(1e-3, t.z_now()))
#         g = max(self.gate_px, self.gate_wfrac * (tb[2] - tb[0])) + 40.0 * dt
#         gz = self.gate_z + 0.15 * dt
#         return du <= g and dz <= gz, du / g + dz / gz, du, dz''')
# rep('''    def _associate(self, props, latest, now):
#         """Perception identity (no warning logic here): see the module notes."""''',
#     '''    def _associate(self, props, latest, now):
#         """Perception identity (no warning logic here): see the module notes."""
#         self._now = now''')
# --- appearance revival after camera turns (RC) -------------------------------------------------------------------
# Confirmed on the walk replay (RC-b): the dressing table was re-warned each time it came back into view after the
# walker turned (11:27:04/07/10/19/23, 11:28:07), because revival is refused after > revive_px of camera motion.
# The filter already solves this with appearance re-identification (HSV histogram, correlation >= 0.85, since v7.2).
# Reused here: a dead, WARNED track may be revived after a large camera move only if the new piece LOOKS the same
# (correlation >= reid_sim), depth within 30 %, comparable size (area ratio <= 2.5), and it died <= reid_s ago.
rep('''    def update(self, now, cum, frame_shift, baseline, alert, latest, depth_status):
        self._persons''', '''    def update(self, now, cum, frame_shift, baseline, alert, latest, depth_status, frame=None):
        self._frame = frame
        self._persons''')
rep('''            return self._update(now, cum, frame_shift, baseline, alert, latest, depth_status)''',
    '''            return self._update(now, cum, frame_shift, baseline, alert, latest, depth_status)''')
rep('''        self.recent_alerts, self.dup_s = [], 5.0''', '''        self.recent_alerts, self.dup_s = [], 5.0
        self.appearance_fn, self.reid_sim, self.reid_s = None, 0.85, 30.0     # set appearance_fn to enable''')
rep('''        self.dead = [dd for dd in self.dead if now - dd[1] <= self.revive_s]''',
    '''        self.dead = [dd for dd in self.dead if now - dd[1] <= max(self.revive_s, self.reid_s if self.appearance_fn else 0)]''')
rep('''                if ok and mv <= self.revive_px:
                    if best is None or sc < best[0]:
                        best = (sc, dd)''', '''                if ok and mv <= self.revive_px and now - t_d <= self.revive_s:
                    if best is None or sc < best[0]:
                        best = (sc, dd)
                elif (self.appearance_fn is not None and t.warned is not None and getattr(t, "hist", None) is not None
                      and abs(p["z"] - t.z_med()) / max(1e-3, t.z_med()) <= 0.30
                      and max(_area(p["box"]), _area(t.box)) / min(_area(p["box"]), _area(t.box)) <= 2.5
                      and not (t.person_maps >= 2 and not on_person(p["box"]))):
                    hp = self._hist(p["box"])
                    sim = self._sim(hp, t.hist)
                    if sim is not None and sim >= self.reid_sim and (best is None or 1.0 - sim < best[0]):
                        best = (1.0 - sim, dd)''')
rep('''                rows.append({"piece": [int(v) for v in p["box"]], "z": round(p["z"], 2), "to": t.id,
                             "why": f"revived after {now - best[1][1]:.1f} s (same foot/depth, camera still)"})''',
    '''                rows.append({"piece": [int(v) for v in p["box"]], "z": round(p["z"], 2), "to": t.id,
                             "why": f"revived after {now - best[1][1]:.1f} s (same foot/depth, camera still, or same "
                                    f"appearance after a camera move)"})''')
rep('''                t.person_maps = t.person_maps + 1 if on_person(p["box"]) else 0''',
    '''                t.person_maps = t.person_maps + 1 if on_person(p["box"]) else 0
                if self.appearance_fn is not None and (t.hits % 5 == 1 or getattr(t, "hist", None) is None):
                    hh = self._hist(p["box"])
                    if hh is not None:
                        t.hist = hh''')
rep('''    def _idw(self, d, now):''', '''    def _hist(self, box):
        if self.appearance_fn is None or getattr(self, "_frame", None) is None:
            return None
        try:
            return self.appearance_fn(self._frame, [int(v) for v in box])
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def _sim(h1, h2):
        if h1 is None or h2 is None:
            return None
        import cv2
        return float(cv2.compareHist(h1, h2, cv2.HISTCMP_CORREL))

    def _idw(self, d, now):''')
# --- warning memory: nearer at the same bearing -> URGENT, never silence (RC) ---------------------------------------
# Walking up to an obstruction often breaks its identity (the layer cannot look while the camera moves). That is a
# WARNING-MEMORY question, kept out of perception identity: when a NEW would be issued for a track at the same bearing
# (image column of the foot, raw or camera-compensated) as a WARNED track that ended <= 10 s ago, and it is clearly
# nearer (<= urgent_ratio of the depth at which that one was warned), it is announced as URGENT instead of NEW.
# This rule can only turn a NEW into an URGENT; it never suppresses a warning.
rep('''            self.dead.append([t, now, 0.0])
            self.ids["died"] += 1''', '''            self.dead.append([t, now, 0.0])
            self.ids["died"] += 1
            if t.warned is not None:
                self.warned_dead.append({"t": now, "box": t.box_now(cum), "cum": tuple(cum), "zw": t.warned[1],
                                         "id": t.id})''')
rep('''        self.recent_alerts, self.dup_s = [], 5.0''', '''        self.recent_alerts, self.dup_s = [], 5.0
        self.warned_dead = []''')
rep('''            reason = ("inside the larger warned region #%s, kept apart" % t.inside_region''',
    '''            self.warned_dead = [w for w in self.warned_dead if now - w["t"] <= 10.0]
            near_prev = None
            fx = 0.5 * (bx[0] + bx[2])
            live_warned = [{"t": now, "box": o.box_now(cum), "cum": tuple(cum), "zw": o.warned[1], "id": o.id}
                           for o in self.tracks if o is not t and o.warned is not None]
            for w in self.warned_dead + live_warned:
                wb = w["box"]
                wbc = _shift(wb, cum[0] - w["cum"][0], cum[1] - w["cum"][1])
                tol = max(60.0, 0.5 * (wb[2] - wb[0]))
                same_bearing = (abs(fx - 0.5 * (wb[0] + wb[2])) <= tol or abs(fx - 0.5 * (wbc[0] + wbc[2])) <= tol)
                if same_bearing and t.z_now() <= self.urgent_ratio * w["zw"]:
                    near_prev = w
                    break
            if near_prev is not None:
                out.append(self._say("urgent", t, cum, now, "nearer than the obstruction warned at this bearing %.1f s "
                                     "ago (%.2f vs %.2f; identity not kept)" % (now - near_prev["t"], t.z_now(),
                                                                                near_prev["zw"])))
                if near_prev in self.warned_dead:
                    self.warned_dead.remove(near_prev)
                continue
            reason = ("inside the larger warned region #%s, kept apart" % t.inside_region''')
# --- people are left to the detector (RC) ----------------------------------------------------------------------
# Confirmed on the bag/stool window (RC-c: 24 NEW + 14 URGENT in 4.4 min, mostly the owner walking around in front of the
# camera): every reappearance of a moving person became a new identity; the link to the detector's person track was
# not stable while they moved, and the bearing rule turned many into URGENT. The detector names people reliably and
# warns about them itself (its own repeat logic). The class-independent layer is for UNNAMED obstacles: it makes no
# NEW/URGENT decision for a track that is currently a person's body (detector person box, piece >= half its height).
rep('''        # 5) NEW obstruction
        for t in sorted(confirmed, key=lambda t: t.z_now()):
            if t.warned is not None:
                continue''', '''        # 5) NEW obstruction
        for t in sorted(confirmed, key=lambda t: t.z_now()):
            if t.warned is not None or t.person_maps >= 1:
                continue''')
rep('''            live_warned = [{"t": now, "box": o.box_now(cum), "cum": tuple(cum), "zw": o.warned[1], "id": o.id}
                           for o in self.tracks if o is not t and o.warned is not None]''',
    '''            live_warned = [{"t": now, "box": o.box_now(cum), "cum": tuple(cum), "zw": o.warned[1], "id": o.id}
                           for o in self.tracks if o is not t and o.warned is not None and o.person_maps == 0]''')
rep('''            for t in sorted(confirmed, key=lambda t: t.z_now()):
                if t.warned is None or now - t.warned[0] < self.hazard_gap:
                    continue''', '''            for t in sorted(confirmed, key=lambda t: t.z_now()):
                if t.warned is None or now - t.warned[0] < self.hazard_gap or t.person_maps >= 1:
                    continue''')
open(os.path.join(HERE, "hazard_layer.py"), "w", encoding="utf-8").write(s)
print("built v8.2 hazard_layer.py")
