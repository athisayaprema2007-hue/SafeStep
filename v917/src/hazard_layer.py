#!/usr/bin/env python3
"""v8.2 DEV: ongoing-hazard layer in SHADOW mode (logs what it WOULD say; never speaks, never changes warnings).

Why: the v7.x warning filter is an announce-once queue. It ranks only objects confirmed on the same frame (0 times
in 3 h 20 min live) and cannot see unnamed obstacles the detector misses, or new objects inside an old warned
region. This layer keeps ALL current in-path obstructions:
  - persistent tracks of depth-geometry proposals (obstacle_proposals.py; no class names needed), and
  - the existing warning filter's in-path tracks (YOLO and floor model),
and proposes a warning when
  NEW     : a persistent proposal track appears that no warning (baseline or shadow) has covered, or
  URGENT  : an already-warned obstruction has become clearly nearer (fresh relative depth <= urgent_ratio of the
            depth when it was last warned, confirmed on 2 consecutive fresh depth maps) and it is the nearest one.
It NEVER proposes "path clear": no proposals can mean failed perception, not an unobstructed route.

Duplicates across sources: a proposal track that overlaps a baseline track of comparable size is the SAME object.
When the baseline warns that track, the proposal counts as warned too; when the baseline is about to warn
(track in path but not yet confirmed), the shadow waits up to defer_s before warning itself.
Swallowing: a proposal lying inside a baseline region more than swallow_ratio times its area is NOT merged with it
(an old warned region that grew over a new object must not make the new object "already warned").
Repeats (v8.2): a warned obstruction that disappears and comes back keeps its identity (and so its warning)
only through a REVIVAL: same foot point and depth, within revive_s, camera nearly still. See the v8.2 notes.
Depth freshness: decisions need depth status ok, depth <= max_age_s old, and camera motion since that depth map
<= max_shift_px. Otherwise the layer is "unavailable" for that frame: no shadow decision, baseline untouched.
All distances are RELATIVE model values (metric depth failed the tape check). Thresholds are TENTATIVE.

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
- Growth-triggered alerts: none (disabled while identity is rebuilt). Narrow hazards: v8.2b in-path rule (see in_path):
  filter rule OR base centre in the central 60 % of the corridor; far pole vs door-frame edge NOT distinguishable.
Identity log (idlog_path): one line per depth map with every assignment and its reason, plus birth/death/revival
events."""
import collections
import json
import time

import numpy as np


def _area(b):
    return max(1.0, (b[2] - b[0]) * (b[3] - b[1]))


def _inter(a, b):
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def _iou(a, b):
    i = _inter(a, b)
    return i / (_area(a) + _area(b) - i)


def _shift(b, dx, dy):
    return [b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy]


class PTrack:
    _next = 1

    def __init__(self, p, cum, seq, now):
        self.id = PTrack._next
        PTrack._next += 1
        self.box, self.ref = list(p["box"]), tuple(cum)       # box in the coordinates of camera position `ref`
        self.z = [(seq, p["z"])]
        self.seen = [True]                                    # per depth map since birth (last `window`)
        self.first_t, self.last_t, self.hits = now, now, 1
        self.confirmed_t = None
        self.warned = None                                    # (time, z, how) once covered by any warning
        self.link = None                                      # baseline track id it is the same object as
        self.inside_region = None                             # baseline region id it lies inside (not merged)
        self.defer_since = None
        self.urgent_streak = 0
        self.feet = [(0.5 * (p["box"][0] + p["box"][2]), p["box"][3], tuple(cum))]   # matched foot points (+ ref)
        self.person_maps = 0                             # depth maps on which this track overlapped a detected person

    def foot_med(self, cum):
        xs = sorted(f[0] + cum[0] - f[2][0] for f in self.feet[-5:])
        ys = sorted(f[1] + cum[1] - f[2][1] for f in self.feet[-5:])
        return xs[len(xs) // 2], ys[len(ys) // 2]

    def z_med(self):
        zs = sorted(z for _, z in self.z[-5:])
        return zs[len(zs) // 2]

    def moving_ref(self, cum, min_step=4.0):
        """v9.15 T: where a STEADILY MOVING track's foot point is expected now: one step on from its last matched
        foot point. None unless its last two matched steps are one movement (each >= min_step px, the same
        direction within ~45 degrees, lengths within a factor 2.5). TENTATIVE numbers."""
        if len(self.feet) < 3:
            return None
        a, b, c = [(f[0] + cum[0] - f[2][0], f[1] + cum[1] - f[2][1]) for f in self.feet[-3:]]
        d1, d2 = (b[0] - a[0], b[1] - a[1]), (c[0] - b[0], c[1] - b[1])
        n1, n2 = (d1[0] ** 2 + d1[1] ** 2) ** 0.5, (d2[0] ** 2 + d2[1] ** 2) ** 0.5
        if min(n1, n2) < min_step or max(n1, n2) > 2.5 * min(n1, n2) or d1[0] * d2[0] + d1[1] * d2[1] < 0.7 * n1 * n2:
            return None
        return c[0] + 0.5 * (d1[0] + d2[0]), c[1] + 0.5 * (d1[1] + d2[1])

    def z_trend(self, min_change=0.03):
        """v9.15 T: the depth a track that is steadily coming nearer / going away is expected to have now (its last
        matched depth, one step on), or None unless its last two matched steps changed it the same way by >= 3 %."""
        if len(self.z) < 3:
            return None
        a, b, c = [max(1e-3, z) for _, z in self.z[-3:]]
        r1, r2 = b / a, c / b
        if (r1 - 1.0) * (r2 - 1.0) <= 0 or min(abs(r1 - 1.0), abs(r2 - 1.0)) < min_change:
            return None
        return c * (r1 * r2) ** 0.5

    def box_now(self, cum):
        return _shift(self.box, cum[0] - self.ref[0], cum[1] - self.ref[1])

    def z_now(self):
        return self.z[-1][1]


class HazardShadow:
    def __init__(self, frame_w, frame_h, log_path=None, need=3, window=4, max_miss_s=1.2, max_age_s=0.6,
                 max_shift_px=40.0, urgent_ratio=0.75, urgent_need=2, nearest_band=0.15, hazard_gap_s=4.0,
                 global_gap_s=1.5, defer_s=1.5, link_overlap=0.5, swallow_ratio=3.0, match_iou=0.25,
                 match_z=0.25, memory_s=60.0, still_px=80.0, path_test=None, mem_overlap=0.5, mem_z=0.30,
                 gate_px=35.0, gate_wfrac=0.35, gate_z=0.20, merge_z=0.30, part_z=0.25, revive_s=10.0,
                 revive_px=80.0, idlog_path=None, corridor=None, min_overlap=0.25, min_height_frac=0.08,
                 central_frac=0.60, wall=None):
        self.W, self.H = frame_w, frame_h
        self.need, self.window, self.max_miss_s = need, window, max_miss_s
        self.max_age, self.max_shift = max_age_s, max_shift_px
        self.urgent_ratio, self.urgent_need, self.band = urgent_ratio, urgent_need, nearest_band
        self.hazard_gap, self.global_gap, self.defer_s = hazard_gap_s, global_gap_s, defer_s
        self.link_overlap, self.swallow_ratio = link_overlap, swallow_ratio
        self.match_iou, self.match_z, self.memory_s, self.still_px = match_iou, match_z, memory_s, still_px
        # path_test(box) -> bool: the SAME in-path rule as the warning filter (Corridor.assess: base centre inside
        # and >= 25 % of the corridor width, or >= 60 %), so both sources agree on what is "in the path". It also
        # drops thin depth-edge slivers (door frames, wardrobe edges) and the corridor-edge structures.
        self.path_test = path_test
        self.mem_overlap, self.mem_z = mem_overlap, mem_z
        self.n_path_rejected = 0
        self.gate_px, self.gate_wfrac, self.gate_z = gate_px, gate_wfrac, gate_z
        self.merge_z, self.part_z, self.revive_s, self.revive_px = merge_z, part_z, revive_s, revive_px
        self.dead = []                     # (track, t_death, camera motion since death)
        self.corridor, self.min_overlap, self.min_height_frac, self.central_frac = (corridor, min_overlap,
                                                                                    min_height_frac, central_frac)
        self.n_central_kept = 0
        self.recent_alerts, self.dup_s = [], 5.0
        self.warned_dead = []
        self.appearance_fn, self.reid_sim, self.reid_s = None, 0.85, 30.0     # set appearance_fn to enable
        self.static_revive_s = 0.0        # v9.1 H1: OFF by default (no benefit shown on real footage); tests use 120
        self.cover_s = 10.0               # v9.1 H2: just-warned region covers pieces inside it
        self.occluder_top, self.occluder_h = 0.06, 0.85     # v9.1 H3: near-lens piece (top of image, nearly full height)
        self.warned_regions = []          # (t, box, cum, z or None) of recent warnings, both layers
        # v9.1 A1 announced-area memory (see make_v91.py)
        self.area_on, self.area_s, self.area_px, self.area_in = False, 120.0, 12.0, 0.80   # v9.2: OFF by default
        self.area_near, self.area_cell, self.area_diff = 0.10, 12, 22.0    # 12 half-resolution samples = 24 px blocks
        # v9.2 F5 delivery acknowledgment
        self.require_ack, self.speech_ok = False, True
        self.acks = collections.deque()   # (ptrack id, status) from the speech thread
        self.pending = {}                 # ptrack id -> its LATEST unsettled attempt (same record as in attempts)
        self.attempts = {}                # v9.5 A: attempt number -> record of every speech request not yet settled
        self.say_seq = 0                  # v9.5 A: number of the last speech request of this layer
        self.pending_max_s = 15.0         # v9.3 R1: no final speech report for this long -> treated as failed
        self.revoked_bids = {}            # v9.3 R3: existing-filter track id -> time its coverage was revoked
        self.bid_attempt = {}             # v9.4 C: existing-filter track id -> number of its latest alert attempt
        self.area = None                  # dict(ref, z, t, base, moved) on a quarter-resolution grid
        self.link_stable = 10             # frames (~0.7 s at 15 fps) of the same link before a filter warning is inherited
        self.idlog = open(idlog_path, "w", buffering=1) if idlog_path else None
        self.miss_maps_limit, self.max_unseen_s = 4, 10.0
        self.ids = {"assigned": 0, "merged_view": 0, "part_of": 0, "revived": 0, "born": 0, "died": 0, "fragment": 0}
        self._edge = {}                    # v9.13 C5: recent coverage of pieces at the edge of the route
        self._age = None
        self.wall = wall or (lambda: time.strftime("%H:%M:%S"))
        self.log = open(log_path, "w", buffering=1) if log_path else None
        self.tracks = []
        self.memory = []          # warned places: dict(box, ref, z, t, moved)
        self.last_seq = -1
        self.last_say = -1e9
        self.state = "init"
        self.n = {"new": 0, "urgent": 0, "covered_by_baseline": 0, "deferred": 0, "unavailable_frames": 0,
                  "frames": 0, "revived": 0, "swallow_kept_apart": 0, "errors": 0}
        self.decisions = []       # (t, kind, ptrack id, z, box, reason) - for replay scoring

    # ------------------------------------------------------------------------------------------------------------
    def update(self, now, cum, frame_shift, baseline, alert, latest, depth_status, frame=None):
        self._frame = frame
        self._cum = tuple(cum)
        self._persons = [b["box"] for b in (baseline or []) if b.get("label") == "person"]
        """Call once per frame AFTER the warning filter. Never raises (errors are counted and logged).
        baseline: list of dict(id, label, box, inside, alerted, decision) for the filter's live tracks.
        alert: the baseline warning issued this frame (dict id/label/box) or None.
        latest: ProposalWorker.latest() (dict seq, t_cap, shift, props, info) or None.
        Returns the list of shadow decisions made this frame (dicts)."""
        try:
            return self._update(now, cum, frame_shift, baseline, alert, latest, depth_status)
        except Exception as e:  # noqa: BLE001 - shadow logic must never touch warnings
            self.n["errors"] += 1
            self._write({"error": repr(e)}, now)
            return []

    def _update(self, now, cum, frame_shift, baseline, alert, latest, depth_status):
        self.n["frames"] += 1
        self._take_acks(now)                                                              # v9.2 F5
        moved = abs(frame_shift[0]) + abs(frame_shift[1])
        if moved > 2.0:
            for dd in self.dead:
                dd[2] += moved
            for w in self.warned_regions:           # v9.1 H2: camera motion since each recent warning
                w[4] += moved
            if self.area is not None:               # v9.1 A1: summed movement (frames moving more than 2 px)
                self.area["moved"] += moved
        # v9.2 F2: also the camera's net EXCURSION since the memory / the warning. Movements under 2 px per frame
        # were never counted above, so a slow drift never reached the limit.
        for dd in self.dead:                         # v9.2 S1
            e = dd[3]
            e[0], e[1], e[2], e[3] = min(e[0], cum[0]), max(e[1], cum[0]), min(e[2], cum[1]), max(e[3], cum[1])
        for w in self.warned_regions:
            w[5][0], w[5][1] = min(w[5][0], cum[0]), max(w[5][1], cum[0])
            w[5][2], w[5][3] = min(w[5][2], cum[1]), max(w[5][3], cum[1])
        if self.area is not None:
            e = self.area["exc"]
            e[0], e[1], e[2], e[3] = min(e[0], cum[0]), max(e[1], cum[0]), min(e[2], cum[1]), max(e[3], cum[1])
            if self.area["moved"] > self.area_px or max(e[1] - e[0], e[3] - e[2]) > self.area_px:
                self.area = None
                self._write({"kind": "announced_area_reset", "why": "camera moved"}, now)
        self.dead = [dd for dd in self.dead if now - dd[1] <= max(self.revive_s, self.reid_s if self.appearance_fn else 0,
                                                                   self.static_revive_s if self.appearance_fn else 0)]
        # 1) freshness of the perception this layer depends on
        fresh, why = True, ""
        if depth_status != "ok":
            fresh, why = False, f"depth {depth_status}"
        elif latest is None:
            fresh, why = False, "no proposals yet"
        else:
            age = now - latest["t_cap"]
            self._age = age
            sh = abs(cum[0] - latest["shift"][0]) + abs(cum[1] - latest["shift"][1])
            if age > self.max_age:
                fresh, why = False, f"stale depth {age:.2f} s"
            elif sh > self.max_shift:
                fresh, why = False, f"camera moved {sh:.0f} px since depth"
            elif latest.get("info", {}).get("why") and not latest["props"]:
                fresh, why = False, "proposals unavailable: " + latest["info"]["why"]
        # 2) new depth map -> associate proposals with tracks
        if latest is not None and latest["seq"] != self.last_seq and fresh:
            self.last_seq = latest["seq"]
            props = [p for p in latest["props"] if p["in_path"]]
            if self.corridor is not None:
                # v9.11 A: ENTER by the in-path rule (unchanged); a piece of an identity that is already tracked
                # STAYS by the warning filter's stay rule. Without this the rule was applied afresh to every map and
                # an object at the edge of the route flipped in and out (live: proposed on 100 % of the maps,
                # accepted on 0-12 %).
                keep = [p for p in props if self._enters_path(p, now) or self._stays_in_path(p, latest["shift"])]
                self.n_path_rejected += len(props) - len(keep)
                props = keep
            elif self.path_test is not None:
                keep = [p for p in props if self.path_test(p["box"])]
                self.n_path_rejected += len(props) - len(keep)
                props = keep
            self._associate(props, latest, now)
        def _dead(t):
            return getattr(t, "miss_maps", 0) >= self.miss_maps_limit or now - t.last_t > self.max_unseen_s
        for t in [t for t in self.tracks if _dead(t)]:
            c0 = getattr(self, "_cum", (0.0, 0.0))
            self.dead.append([t, now, 0.0, [c0[0], c0[0], c0[1], c0[1]]])     # v9.2 S1: + camera excursion since death
            self.ids["died"] += 1
            if t.warned is not None and not str(t.warned[2]).startswith("unspoken"):     # v9.11 B: never spoken
                self.warned_dead.append({"t": now, "box": t.box_now(cum), "cum": tuple(cum), "zw": t.warned[1],
                                         "id": t.id})
            self._idw({"event": "died", "track": t.id, "warned": t.warned is not None, "z": round(t.z_now(), 2),
                       "foot": [int(v) for v in self._foot(t.box_now(cum))]}, now)
        self.tracks = [t for t in self.tracks if not _dead(t)]
        # 3) links to the baseline (same object) / swallowing (inside a much larger region: kept apart)
        base_in = [b for b in baseline if b["inside"]]
        for t in self.tracks:
            bx = t.box_now(cum)
            prev_link = t.link
            t.link, t.inside_region = None, None
            best, best_iou = 0.0, 0.0
            for b in base_in:
                inter = _inter(bx, b["box"])
                c_p, c_b = inter / _area(bx), inter / _area(b["box"])
                big = _area(b["box"]) > self.swallow_ratio * _area(bx)
                if c_p >= self.link_overlap and big:
                    t.inside_region = b["id"]
                    continue
                o = max(_iou(bx, b["box"]), min(c_p, c_b) if not big else 0.0, c_b if c_b >= 0.6 else 0.0)
                if o >= max(0.3, best):
                    best, t.link, best_iou = o, b["id"], _iou(bx, b["box"])
            t.link_n = getattr(t, "link_n", 0) + 1 if (t.link is not None and t.link == prev_link) else (
                1 if t.link is not None else 0)
            t.link_iou = best_iou
        # 4) a baseline warning this frame covers the proposal tracks linked to that object
        if alert is not None:
            for t in self.tracks:
                if t.link == alert["id"] and t.warned is None and (t.link_n >= self.link_stable or t.link_iou >= 0.3):
                    t.warned = (now, t.z_now(), "baseline")
                    t.cover_bid = alert["id"]                # v9.3 R3: WHICH existing warning justifies this
                    t.cover_attempt = alert.get("attempt")   # v9.4 C: ... and which delivery attempt
                    self.n["covered_by_baseline"] += 1
                    self._write({"kind": "covered_by_baseline", "ptrack": t.id, "baseline_id": alert["id"],
                                 "label": alert["label"], "z": t.z_now()}, now)
        if alert is not None:
            self.warned_regions.append([now, list(alert["box"]), tuple(cum), None, 0.0,
                                        [cum[0], cum[0], cum[1], cum[1]]])                # v9.1 H2
            self.last_say = now                 # one speech gap across sources (no warning right on top of another)
            self.recent_alerts.append((now, list(alert["box"]), alert.get("label"), alert["id"], alert.get("attempt")))
            self.revoked_bids.pop(alert["id"], None)         # a NEW attempt for that track
            self.bid_attempt[alert["id"]] = alert.get("attempt")
        self.recent_alerts = [a for a in self.recent_alerts if now - a[0] <= self.dup_s]
        baseline_alerted = {b["id"] for b in baseline if b["alerted"]}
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
                t.cover_bid = t.link
                t.cover_attempt = self.bid_attempt.get(t.link)
        out = []
        if not fresh:
            self.state = "unavailable: " + why
            self.n["unavailable_frames"] += 1
            return out
        self.state = "ok"
        confirmed = [t for t in self.tracks if t.confirmed_t is not None and t.last_t >= now - 0.5]
        # 5) NEW obstruction
        for t in sorted(confirmed, key=lambda t: t.z_now()):
            if t.warned is not None or t.person_maps >= 1:
                continue
            if getattr(t, "retry_after", 0.0) > now:      # v9.2 F5: several undelivered attempts -> back off
                continue
            link_pending = t.link is not None and t.link not in baseline_alerted
            if link_pending:
                if t.defer_since is None:
                    t.defer_since = now
                    self.n["deferred"] += 1
                if now - t.defer_since < self.defer_s:
                    continue                      # the baseline is confirming the same object: let it speak
            if now - self.last_say < self.global_gap:
                continue
            bx = t.box_now(cum)
            if bx[1] <= self.occluder_top * self.H and (bx[3] - bx[1]) >= self.occluder_h * self.H:
                if not getattr(t, "occluder_logged", False):
                    t.occluder_logged = True
                    self._write({"kind": "not_floor_obstruction", "ptrack": t.id, "box": [int(v) for v in bx],
                                 "why": "reaches the top of the image and fills it (near the lens): left to camera "
                                        "health and the existing warnings"}, now)
                continue                          # v9.1 H3
            why_area = self._area_covered(bx, t.z_now(), now)
            if why_area is not None:              # v9.1 A1
                t.warned = (now, t.z_now(), "announced area")
                self.n["covered_by_baseline"] += 1
                self._write({"kind": "covered_announced_area", "ptrack": t.id, "box": [int(v) for v in bx],
                             "z": round(t.z_now(), 3), "why": why_area}, now)
                continue
            self.warned_regions = [w for w in self.warned_regions if now - w[0] <= self.cover_s]
            cov = None
            for w in self.warned_regions:
                wb = _shift(w[1], cum[0] - w[2][0], cum[1] - w[2][1])
                # only PARTS OF THE SAME THING: a region this layer warned, at a similar depth (within 25 %). A piece
                # inside a baseline region (depth unknown) or at another depth may be a new object: never covered.
                if (w[3] is not None and w[4] <= self.revive_px
                        and max(w[5][1] - w[5][0], w[5][3] - w[5][2]) <= self.revive_px
                        and _inter(bx, wb) >= 0.6 * _area(bx)
                        and abs(t.z_now() - w[3]) <= 0.25 * w[3]):
                    cov = w
                    break
            if cov is not None:                   # v9.1 H2
                t.warned = (now, t.z_now(), "covered by a region warned just before")
                # v9.5 G: if the warning that region came from is still undelivered, this coverage depends on it
                src_aid = cov[6] if len(cov) > 6 else None
                t.cover_src = src_aid if src_aid in self.attempts else None
                self.n["covered_by_baseline"] += 1
                self._write({"kind": "covered_recent_region", "ptrack": t.id, "box": [int(v) for v in bx],
                             "why": "inside a region warned %.1f s ago, not nearer" % (now - cov[0])}, now)
                continue
            dup = [a for a in self.recent_alerts
                   if max(_area(bx), _area(a[1])) / min(_area(bx), _area(a[1])) <= self.swallow_ratio
                   and _iou(bx, a[1]) >= 0.3]
            if dup:
                t.warned = (now, t.z_now(), "baseline same place")
                t.cover_bid = dup[0][3] if len(dup[0]) > 3 else None
                t.cover_attempt = dup[0][4] if len(dup[0]) > 4 else None
                self.n["covered_by_baseline"] += 1
                self._write({"kind": "covered_by_baseline", "ptrack": t.id, "label": dup[0][2],
                             "why": "filter warning at the same place %.1f s ago" % (now - dup[0][0])}, now)
                continue
            self.warned_dead = [w for w in self.warned_dead if now - w["t"] <= 10.0]
            near_prev = None
            fx = 0.5 * (bx[0] + bx[2])
            live_warned = [{"t": now, "box": o.box_now(cum), "cum": tuple(cum), "zw": o.warned[1], "id": o.id}
                           for o in self.tracks if o is not t and o.warned is not None and o.person_maps == 0
                           and not str(o.warned[2]).startswith("unspoken")]                  # v9.11 B
            for w in self.warned_dead + live_warned:
                wb = w["box"]
                wbc = _shift(wb, cum[0] - w["cum"][0], cum[1] - w["cum"][1])
                tol = max(60.0, 0.5 * (wb[2] - wb[0]))
                same_bearing = (abs(fx - 0.5 * (wb[0] + wb[2])) <= tol or abs(fx - 0.5 * (wbc[0] + wbc[2])) <= tol)
                if same_bearing and t.z_now() <= self.urgent_ratio * w["zw"]:
                    near_prev = w
                    break
            if near_prev is not None:
                # v9.13 C6 (owner 2026-11-22): this is ANOTHER obstruction's earlier warning, not this one's history.
                # It gives an ordinary first warning; "urgent" comes only from the same identity (step 6 below).
                out.append(self._say("new", t, cum, now, "nearer than another obstruction warned at this bearing %.1f s "
                                     "ago (%.2f vs %.2f): first warning, not urgent" % (now - near_prev["t"], t.z_now(),
                                                                                         near_prev["zw"])))
                if near_prev in self.warned_dead:
                    self.warned_dead.remove(near_prev)
                continue
            reason = ("inside the larger warned region #%s, kept apart" % t.inside_region
                      if t.inside_region is not None else
                      "baseline did not warn within %.1f s" % self.defer_s if link_pending else
                      "no baseline track" if t.link is None else "new")
            out.append(self._say("new", t, cum, now, reason))
        # 6) MORE URGENT: a warned obstruction clearly nearer than when last warned, and the nearest one
        if confirmed and now - self.last_say >= self.global_gap:
            nearest = min(t.z_now() for t in confirmed)
            for t in sorted(confirmed, key=lambda t: t.z_now()):
                if t.warned is None or now - t.warned[0] < self.hazard_gap or t.person_maps >= 1:
                    continue
                if t.z_now() <= self.urgent_ratio * t.warned[1] and t.z_now() <= nearest * (1 + self.band):
                    if t.urgent_streak >= self.urgent_need:
                        out.append(self._say("urgent", t, cum, now,
                                             f"nearer: {t.z_now():.2f} vs {t.warned[1]:.2f} when last warned"))
                        break
        return out

    # ------------------------------------------------------------------------------------------------------------
    def track_active(self, tid, now=None, recent_s=0.8):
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
                        "in_path": True, "alerted": t.warned is not None, "source": "depth",
                        "box": [int(v) for v in b[:4]]})
        return out

    def _enters_path(self, p, now, keep_s=3.0, need=3, cell=48.0):
        """v9.13 C5: the ENTER rule. A piece whose base centre is in the central part of the route enters as before
        (one map). A piece at the EDGE of the route enters only when the MEDIAN of its coverage of the route width
        over the last keep_s seconds (at least `need` depth maps of the same place and depth) reaches the unchanged
        threshold. One wide outline among narrow ones no longer lets side furniture in; a corner that protrudes
        past the threshold on most maps gets in after `need` maps."""
        box, c = p["box"], self.corridor
        x1, y1, x2, y2 = box
        if (y2 - y1) < self.min_height_frac * self.H or y2 < c.y_top:
            return False
        left, right = c.span_at(y2)
        width = max(1.0, right - left)
        cx = 0.5 * (x1 + x2)
        m = 0.5 * (1.0 - self.central_frac) * width
        if left + m <= cx <= right - m:
            return self.in_path(box)                         # central: exactly the rule of v9.12
        frac = max(0.0, min(x2, right) - max(x1, left)) / width
        if frac >= 0.6:
            return True                                      # it blocks most of the route: no waiting
        key = ("L" if cx < 0.5 * (left + right) else "R", int(cx // cell), int(round(np.log(max(p["z"], 0.1)) / 0.25)))
        for k in [k for k, v in self._edge.items() if not v or now - v[-1][0] > keep_s]:
            del self._edge[k]
        self._edge.setdefault(key, []).append((now, frac, left <= cx <= right))
        near = [e for k, v in self._edge.items() if k[0] == key[0] and abs(k[1] - key[1]) <= 1 and abs(k[2] - key[2]) <= 1
                for e in v if now - e[0] <= keep_s]
        self._edge[key] = [e for e in self._edge[key] if now - e[0] <= keep_s][-24:]
        if len(near) < need:
            return False
        fr = sorted(e[1] for e in near)[len(near) // 2]
        centre_in = sum(1 for e in near if e[2]) * 2 > len(near)
        return centre_in and fr >= self.min_overlap

    def in_path(self, box):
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

    def _fragment_of(self, p, cum, now, whole=(), inside=0.6, lower=0.05):
        """v9.13 C4 -> (identity, its revival-cache entry or None) if piece p is a fragment of a WARNED identity, else
        None. Conditions, all of them: the warning was really delivered (not pending, failed or unspoken); the piece lies
        mostly inside the identity's last extent; its depth is within the identity gate and it is not standing
        LOWER in the picture than the identity did (something on the floor in front of it is a new object); the
        identity is live, or dropped out no longer than revive_s ago with the camera still; and the identity is NOT
        seen whole on this map (`whole`: ids whose own piece covers >= 60 % of their warned extent). A person is
        never a fragment and never has fragments.
        KNOWN GAP: while the warned identity is partly hidden, a new object inside its extent, at its depth and not
        standing lower, cannot be told from a fragment and gets no warning of its own."""
        b = p["box"]
        for t, dd in [(t, None) for t in self.tracks] + [(d_[0], d_) for d_ in self.dead]:
            # only an identity whose CURRENT warning was really delivered (playback reported); not one that is only
            # pending, failed, decided while muted, or covered by the other layer
            if t.warned is None or getattr(t, "warn_heard", None) != t.warned or t.person_maps >= 1:
                continue
            if t.id in whole:
                # The warned identity is itself seen WHOLE on this depth map (its own piece covers its warned
                # extent). A further piece inside it is then not a fragment of it but something ADDED: a new
                # object placed against it. It keeps its own first warning.
                continue
            if dd is not None:
                mv = max(dd[2], dd[3][1] - dd[3][0], dd[3][3] - dd[3][2])
                if mv > self.revive_px or now - dd[1] > self.revive_s:
                    continue
            # the extent the identity had WHEN IT WAS WARNED (its current box may already be one of its fragments)
            wb = getattr(t, "warn_box", None)
            tb = _shift(wb, cum[0] - t.warn_ref[0], cum[1] - t.warn_ref[1]) if wb is not None else t.box_now(cum)
            zt = t.warned[1]                                 # ... and the depth at which it was warned
            if (_inter(b, tb) >= inside * _area(b)
                    and abs(p["z"] - zt) <= self.gate_z * max(1e-3, zt)
                    and b[3] <= tb[3] + lower * (tb[3] - tb[1])):
                return t, dd
        return None

    def _stays_in_path(self, p, cum):
        """v9.11 A: hysteresis. True if this piece belongs to an identity the layer already tracks (same foot point
        and depth, or its foot lies inside that identity's extent at a similar depth; live or still revivable) AND
        the warning filter's STAY rule holds for it (base centre inside the corridor, or >= 15 % of its width)."""
        try:
            if not self.corridor.assess(p["box"], self.min_overlap, self.min_height_frac, was_inside=True)[0]:
                return False
            fp = self._foot(p["box"])
            for t in list(self.tracks) + [dd[0] for dd in self.dead]:
                if self._gate(p, t, cum)[0]:                 # the same identity (live, or still revivable)
                    self.n_stay_kept = getattr(self, "n_stay_kept", 0) + 1
                    return True
            for t in self.tracks:
                # ... or exactly what _associate will take as PART OF a live identity. The size condition is the
                # same as there: a piece much smaller than the tracked region may be a new object in front of it
                # and must pass the enter rule by itself (it is never let in here, so it cannot become a repeat).
                tb = t.box_now(cum)
                if (tb[0] <= fp[0] <= tb[2] and self._vshare(p["box"], tb)
                        and abs(p["z"] - t.z_now()) / max(1e-3, t.z_now()) <= self.part_z
                        and _area(tb) <= self.swallow_ratio * _area(p["box"]) and t.person_maps < 2):
                    self.n_stay_kept = getattr(self, "n_stay_kept", 0) + 1
                    return True
        except Exception:  # noqa: BLE001 - on any doubt the enter rule alone decides, as before
            return False
        return False

    @staticmethod
    def _vshare(a, b):
        """True if box a's vertical centre lies inside box b's vertical extent, or b's inside a's."""
        ca, cb = 0.5 * (a[1] + a[3]), 0.5 * (b[1] + b[3])
        return b[1] <= ca <= b[3] or a[1] <= cb <= a[3]

    @staticmethod
    def _foot(box):
        return (0.5 * (box[0] + box[2]), box[3])

    def _gate(self, p, t, cum, live=False):
        """(ok, score, du, dz): foot-point distance and depth ratio between a piece and a track.
        v9.15 T: for a LIVE track that is steadily moving (PTrack.moving_ref / z_trend) the piece may also be at the
        place / depth that movement puts the track now. The gate sizes are the same; the median of the last matched
        points lags a moving object by up to two steps, which made one moving object several identities."""
        tb = t.box_now(cum)
        fp, ft, zm = self._foot(p["box"]), t.foot_med(cum), t.z_med()
        g = max(self.gate_px, self.gate_wfrac * (tb[2] - tb[0]))

        def hyp(f, z):
            # v9.2 F1: the foot POINT, as documented. Only the horizontal distance was used, so two objects at the same
            # x and depth but far apart vertically were one identity (and the second inherited the first one's warning).
            du = ((fp[0] - f[0]) ** 2 + (fp[1] - f[1]) ** 2) ** 0.5
            dz = abs(p["z"] - z) / max(1e-3, z)
            return du <= g and dz <= self.gate_z, du / g + dz / self.gate_z, du, dz
        best = hyp(ft, zm)                                   # where the track WAS (median of its last points)
        if live:
            # v9.16 I: the moving hypothesis is tested as ONE pair (predicted foot AND predicted depth). v9.15 took the
            # smaller foot distance and the smaller depth difference SEPARATELY, so a piece could pass with the foot
            # of one hypothesis and the depth of the other while fitting neither: a different object appearing where a
            # warned moving one was heading, at the depth it had left, took that identity and its warning (no first
            # warning of its own). Gate sizes unchanged.
            mv, zt = t.moving_ref(cum), t.z_trend()
            if mv is not None or zt is not None:
                cand = hyp(mv if mv is not None else ft, zt if zt is not None else zm)
                if (cand[0], -cand[1]) > (best[0], -best[1]):
                    best = cand
        return best

    def _associate(self, props, latest, now):
        """Perception identity (no warning logic here): see the module notes."""
        cum = latest["shift"]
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
        # merged views FIRST: a piece spanning the foot points of >= 2 live tracks at similar depth, clearly wider than
        # each of them, is a merged outline. It keeps those tracks alive but updates none of them (otherwise the
        # merged box/depth would overwrite one track's geometry).
        merged = {}
        for i, p in enumerate(props):
            spans = [t for t in self.tracks if p["box"][0] <= self._foot(t.box_now(cum))[0] <= p["box"][2]
                     and self._vshare(p["box"], t.box_now(cum))                           # v9.2 F1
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
            p_on = on_person(p["box"])
            for t in self.tracks:
                ok, sc, du, dz = self._gate(p, t, cum, live=True)                         # v9.15 T
                if ok and t.person_maps >= 2 and not p_on:
                    rows.append({"piece": [int(v) for v in p["box"]], "z": round(p["z"], 2), "to": None,
                                 "why": f"not T{t.id}: that track was a person, this piece is not on a person"})
                    continue
                if ok:
                    pairs.append((sc, i, t))
        used, matched = set(), {}
        for sc, i, t in sorted(pairs, key=lambda x: x[0]):
            if i in used or t.id in matched:
                continue
            used.add(i)
            matched[t.id] = i
        alive_seen = set(matched)
        # v9.13 C4: warned identities that are seen WHOLE on this map (their own piece covers their warned extent)
        whole = set()
        for _tid, _i in matched.items():
            _t = next((x for x in self.tracks if x.id == _tid), None)
            _wb = getattr(_t, "warn_box", None) if _t is not None else None
            if _wb is not None:
                _wbs = _shift(_wb, cum[0] - _t.warn_ref[0], cum[1] - _t.warn_ref[1])
                if _inter(props[_i]["box"], _wbs) >= 0.6 * _area(_wbs):
                    whole.add(_tid)
        for i, p in enumerate(props):
            fp = self._foot(p["box"])
            if i in used:
                tid = next(k for k, v in matched.items() if v == i)
                rows.append({"piece": [int(v) for v in p["box"]], "z": round(p["z"], 2), "to": tid,
                             "why": "assigned (foot + depth)"})
                self.ids["assigned"] += 1
                continue
            # v9.13 C4: a FRAGMENT of an identity that was already warned (its outline changed because something
            # stands in front of part of it, or the depth map broke it up). Not a new obstacle.
            frag = self._fragment_of(p, cum, now, whole)
            if frag is not None:
                t, dd = frag
                if dd is not None:                         # the identity had dropped out: it comes back as it was
                    self.dead.remove(dd)
                    self.tracks.append(t)
                    self.ids["revived"] += 1
                    self.n["revived"] += 1
                alive_seen.add(t.id)
                t.last_t = now
                rows.append({"piece": [int(v) for v in p["box"]], "z": round(p["z"], 2), "to": t.id,
                             "why": "fragment of a warned identity (inside its extent, its depth, not nearer, not lower)"})
                self.ids["fragment"] += 1
                used.add(i)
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
                    and self._vshare(p["box"], t.box_now(cum))                            # v9.2 F1
                    and abs(p["z"] - t.z_now()) / max(1e-3, t.z_now()) <= self.part_z
                    and _area(t.box_now(cum)) <= self.swallow_ratio * _area(p["box"])
                    and not (t.person_maps >= 2 and not on_person(p["box"]))
                    # v9.16 I: not a PART when the track's own piece is missing on this map and this piece has the
                    # track's whole size: a same-size piece that failed the foot/depth gate is another object (it
                    # took the warned identity and was never warned). Smaller parts and grown outlines unchanged.
                    and not (t.id not in matched
                             and 0.8 <= _area(p["box"]) / max(1.0, _area(t.box_now(cum))) <= 1.25)]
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
                t, t_d = dd[0], dd[1]
                mv = max(dd[2], dd[3][1] - dd[3][0], dd[3][3] - dd[3][2])     # v9.2 S1: summed movement OR net excursion
                ok, sc, du, dz = self._gate(p, t, cum)
                if ok and t.person_maps >= 2 and not on_person(p["box"]):
                    ok = False                           # a dead PERSON track is not revived by a non-person piece
                if ok and mv <= self.revive_px and now - t_d <= self.revive_s:
                    if best is None or sc < best[0]:
                        best = (sc, dd)
                elif (t.warned is not None and mv <= self.revive_px and now - t_d <= self.static_revive_s
                      and getattr(t, "hist", None) is not None
                      and abs(p["z"] - t.z_med()) <= self.gate_z * max(1e-3, t.z_med())
                      and not (t.person_maps >= 2 and not on_person(p["box"]))
                      and (_iou(p["box"], t.box_now(cum)) >= 0.3
                           or _inter(p["box"], t.box_now(cum)) >= 0.6 * min(_area(p["box"]), _area(t.box_now(cum))))):
                    # v9.1 H1: the warned thing's OLD region still looks the same (nothing new put there) -> same thing
                    sim = self._sim(self._hist(t.box_now(cum)), t.hist)
                    if sim is not None and sim >= self.reid_sim and (best is None or 1.0 - sim < best[0]):
                        best = (1.0 - sim, dd)
                elif (self.appearance_fn is not None and t.warned is not None and getattr(t, "hist", None) is not None
                      and now - t_d <= self.reid_s           # v9.1: the dead list is now kept 120 s for H1 only
                      and abs(p["z"] - t.z_med()) / max(1e-3, t.z_med()) <= 0.30
                      and max(_area(p["box"]), _area(t.box)) / min(_area(p["box"]), _area(t.box)) <= 2.5
                      and not (t.person_maps >= 2 and not on_person(p["box"]))):
                    hp = self._hist(p["box"])
                    sim = self._sim(hp, t.hist)
                    if sim is not None and sim >= self.reid_sim and (best is None or 1.0 - sim < best[0]):
                        best = (1.0 - sim, dd)
                else:
                    why_not.append({"track": t.id, "du": int(du), "dz": round(dz, 2), "moved": int(mv),
                                    "dead_s": round(now - t_d, 1)})
            if best is not None:
                t = best[1][0]
                self.dead.remove(best[1])
                # v9.16 I: a revived identity starts its foot history again at the place it was found. Its old foot
                # points lie where it WAS (up to 60 px away after a camera turn); with them the median kept the next
                # map's piece outside the gate, and only the loose "part of" rule had held the identity together.
                # v9.16a: the history restarts WITH the point where it was found, never empty. Emptied, a later
                # piece of the same map compared with this identity raised IndexError in foot_med(): that map
                # and every following one were abandoned (found in the stationary live run of 23/24 Nov).
                t.feet = [(0.5 * (p["box"][0] + p["box"][2]), p["box"][3], tuple(cum))]
                self.tracks.append(t)
                alive_seen.add(t.id)
                matched[t.id] = i
                used.add(i)
                self.ids["revived"] += 1
                self.n["revived"] += 1
                rows.append({"piece": [int(v) for v in p["box"]], "z": round(p["z"], 2), "to": t.id,
                             "why": f"revived after {now - best[1][1]:.1f} s (same foot/depth, camera still, or same "
                                    f"appearance after a camera move)"})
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
                t.feet.append((0.5 * (p["box"][0] + p["box"][2]), p["box"][3], tuple(cum)))
                t.feet = t.feet[-8:]
                t.person_maps = t.person_maps + 1 if on_person(p["box"]) else 0
                if self.appearance_fn is not None and (t.hits % 5 == 1 or getattr(t, "hist", None) is None):
                    hh = self._hist(p["box"])
                    if hh is not None:
                        t.hist = hh
                t.seen.append(True)
                t.last_t, t.hits = now, t.hits + 1
                if t.warned is not None and p["z"] <= self.urgent_ratio * t.warned[1] and p["z"] <= prev * 1.05:
                    t.urgent_streak += 1
                else:
                    t.urgent_streak = 0
            else:
                t.seen.append(t.id in alive_seen)          # seen as part / merged view: alive, not a new shape
                t.urgent_streak = 0
            t.miss_maps = 0 if (t.id in matched or t.id in alive_seen) else getattr(t, "miss_maps", 0) + 1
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

    def _hist(self, box):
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

    def _grey(self):
        """v9.2 F2: half-resolution samples, all three colour channels (was: quarter-resolution grey)."""
        f = getattr(self, "_frame", None)
        return None if f is None else f[::2, ::2].astype(np.float32)

    def _area_note(self, box, z, now):
        """Remember what was just announced (this layer's own decision): picture, depth and time inside its box."""
        try:
            g = self._grey()
            if g is None or not self.area_on:
                return
            if self.area is None or self.area["base"].shape != g.shape:
                c0 = getattr(self, "_cum", (0.0, 0.0))
                self.area = {"ref": g.copy(), "z": np.full(g.shape[:2], np.nan, np.float32),
                             "t": np.full(g.shape[:2], -1e9, np.float64), "base": g.copy(), "moved": 0.0,
                             "exc": [c0[0], c0[0], c0[1], c0[1]]}
            x1, y1, x2, y2 = [int(v) // 2 for v in box]
            x1, y1 = max(0, x1), max(0, y1)
            self.area["ref"][y1:y2, x1:x2] = g[y1:y2, x1:x2]
            self.area["z"][y1:y2, x1:x2] = z
            self.area["t"][y1:y2, x1:x2] = now
        except Exception:  # noqa: BLE001
            self.area = None

    def _area_covered(self, box, z, now):
        """-> reason string if the candidate is an unchanged, not-nearer part of what this layer already announced."""
        try:
            a, g = self.area, self._grey()
            if a is None or g is None or not self.area_on or g.shape != a["base"].shape:
                return None
            x1, y1, x2, y2 = [int(v) // 2 for v in box]
            x1, y1, x2, y2 = max(0, x1), max(0, y1), min(g.shape[1], x2), min(g.shape[0], y2)
            c = self.area_cell
            if x2 - x1 < c or y2 - y1 < c:
                return None
            ann = ~np.isnan(a["z"][y1:y2, x1:x2]) & (now - a["t"][y1:y2, x1:x2] <= self.area_s)
            if ann.mean() < self.area_in:
                return None
            z_near = float(np.nanmin(np.where(ann, a["z"][y1:y2, x1:x2], np.nan)))
            if z < (1.0 - self.area_near) * z_near:
                return None                               # nearer than what was announced there: never covered
            d = g[y1:y2, x1:x2] - np.where(ann[..., None], a["ref"][y1:y2, x1:x2], a["base"][y1:y2, x1:x2])
            d -= np.median(d, axis=(0, 1))                # an overall change of brightness / colour cast is not content
            hh, ww = (d.shape[0] // c) * c, (d.shape[1] // c) * c
            # v9.2 F2: mean of the ABSOLUTE differences per block and per channel. The signed mean let lighter and
            # darker pixels inside a block cancel (every pixel changed by 80 -> "largest block change 0").
            blocks = np.abs(d[:hh, :ww]).reshape(hh // c, c, ww // c, c, 3).mean(axis=(1, 3)).max(axis=-1)
            if float(blocks.max()) > self.area_diff:
                return None                               # something in the box looks different: decide normally
            return ("unchanged part of an area announced %.0f-%.0f s ago, not nearer (%.2f vs %.2f); largest block "
                    "change %.0f" % (now - float(a["t"][y1:y2, x1:x2][ann].max()),
                                     now - float(a["t"][y1:y2, x1:x2][ann].min()), z, z_near, float(blocks.max())))
        except Exception:  # noqa: BLE001 - on any doubt: not covered
            return None

    def _idw(self, d, now):
        if self.idlog:
            self.idlog.write(json.dumps(dict({"wall": self.wall(), "t": round(now, 3)}, **d)) + "\n")

    # ---- v9.2 F5: a decision is not a delivered warning ----------------------------------------------------
    def set_speech(self, require_ack, speech_ok, now):
        """Main loop, every frame: require_ack = new-layer speech is on; speech_ok = the voice can speak now.
        When the voice comes back, hazards decided while it was off and STILL present are evaluated afresh."""
        back = bool(require_ack) and bool(speech_ok) and not self.speech_ok
        self.require_ack, self.speech_ok = bool(require_ack), bool(speech_ok)
        if back:
            n, n_cache = 0, 0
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
            self._write({"kind": "reevaluate_after_unmute", "tracks": n, "in_revival_cache": n_cache}, now)

    def _revoke(self, t, now, why):
        """v9.3 R3: take back a coverage inherited from the existing filter."""
        bid = getattr(t, "cover_bid", None)
        t.warned, t.cover_bid, t.cover_attempt = None, None, None
        t.defer_since = None              # the existing filter gets its 1.5 s to retry first (no double warning)
        self.n["coverage_revoked"] = self.n.get("coverage_revoked", 0) + 1
        self._write({"kind": "coverage_revoked", "ptrack": t.id, "baseline_id": bid, "why": why}, now)

    def baseline_delivery(self, bid, result, now, attempt=None):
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
            for pend in self.attempts.values():           # v9.5 A: every unsettled attempt
                if pend.get("before_bid") == bid:
                    pend["before"], pend["before_bid"] = None, None
        elif result == "unspoken" and self.require_ack:
            # v9.13 C2: nobody heard that alert. It must not serve as "a filter warning at the same place" for a
            # hazard-layer track that is confirmed a moment later.
            self.recent_alerts = [a for a in self.recent_alerts if not (len(a) > 3 and a[3] == bid)]
            for t in mine:
                t.warned_before, t.before_bid = None, None
                t.warned = (t.warned[0], t.warned[1], "unspoken:baseline")
            self._write({"kind": "coverage_unspoken", "baseline_id": bid, "tracks": [t.id for t in mine]}, now)
        elif result == "delivered":
            self._write({"kind": "coverage_confirmed", "baseline_id": bid, "tracks": [t.id for t in mine]}, now)
        for k in [k for k, v in self.revoked_bids.items() if now - v > 60.0]:
            del self.revoked_bids[k]

    def ack(self, ptrack, status, attempt=None):
        """Speech thread: only hand the report over; it is applied on the main thread in the next update.
        v9.5 A: `attempt` is the number in the decision (d["attempt"]). The main loop always passes it. Without it
        (older callers) the report is matched by its content: 'started', 'failed:launch' and 'dropped' go to the
        track's oldest attempt that has not started, every other final report to its oldest started attempt. That
        is a best guess (a failed old-voice fallback also reports 'failed:launch'). A report that names an attempt
        is never applied to another one."""
        self.acks.append((ptrack, str(status), attempt))

    def _take_acks(self, now):
        for aid, rec in list(self.attempts.items()):    # v9.3 R1 / v9.5 A: bounded PER ATTEMPT
            if now - rec.get("started", rec["t"]) > self.pending_max_s:
                self.acks.append((rec["ptrack"], "failed:no-report", aid))
        while self.acks:
            item = self.acks.popleft()
            pid, status = item[0], item[1]
            aid = item[2] if len(item) > 2 else None
            if aid is not None:
                rec = self.attempts.get(aid)
                if rec is None or rec["ptrack"] != pid:
                    # already settled (or never this track's): it must not touch any other attempt
                    self._write({"kind": "delivery_report_ignored", "ptrack": pid, "attempt": aid, "status": status,
                                 "why": "that attempt is already settled or unknown"}, now)
                    continue
            else:
                # No number: the report can only be matched by what it says. A playback that has started cannot
                # then fail to launch or be dropped unplayed; one that has not started cannot complete or be cut.
                mine = sorted((r for r in self.attempts.values() if r["ptrack"] == pid), key=lambda r: r["attempt"])
                fresh_ = [r for r in mine if "started" not in r]
                if status == "started":
                    mine = fresh_
                elif status.startswith(("failed:launch", "dropped")):
                    mine = fresh_ or mine
                else:
                    mine = [r for r in mine if "started" in r] or mine
                if not mine:
                    continue
                rec = mine[0]
                aid = rec["attempt"]
            if status == "started":
                rec["started"] = now
                self._write({"kind": "delivery", "ptrack": pid, "attempt": aid, "status": status}, now)
                continue
            # v9.3 R2: playback completed, or cut BY the Speaker after its protected part ("cut:<played>:<needed>").
            # "failed:..." (player error, launch error, no report) is never delivered, whatever the elapsed time.
            part = status.split(":")
            delivered = status == "completed" or (part[0] == "cut" and len(part) >= 3 and float(part[2]) > 0
                                                  and float(part[1]) >= float(part[2]))
            del self.attempts[aid]
            if self.pending.get(pid) is rec:
                self.pending.pop(pid, None)
            if delivered:
                _t = next((x for x in self.tracks if x.id == pid), None) or                     next((q[0] for q in self.dead if q[0].id == pid), None)
                if _t is not None and _t.warned == rec["state"]:
                    _t.warn_heard = rec["state"]             # v9.13 C4: THIS warned state was delivered
                self.n["delivered"] = self.n.get("delivered", 0) + 1
                self._area_note(rec["box"], rec["z"], now)
                self._write({"kind": "delivery", "ptrack": pid, "attempt": aid, "status": status,
                             "result": "delivered"}, now)
                continue
            t = next((x for x in self.tracks if x.id == pid), None) or \
                next((dd[0] for dd in self.dead if dd[0].id == pid), None)
            newer = sorted((r for r in self.attempts.values() if r["ptrack"] == pid and r["attempt"] > aid),
                           key=lambda r: r["attempt"])
            if newer and newer[0]["before"] == rec["state"]:
                # v9.5 A: a newer attempt for this hazard is in flight and would restore the state THIS attempt set.
                # This attempt was not delivered, so the newer one must restore what was there before it.
                newer[0]["before"], newer[0]["before_bid"] = rec["before"], rec["before_bid"]
                newer[0]["before_src"] = rec.get("before_src")
                how = "the newer attempt %d now restores to the state before this one" % newer[0]["attempt"]
            elif t is not None and t.warned == rec["state"]:
                t.warned = rec["before"]                    # not heard: the hazard is NOT warned
                how = "warned state restored, the hazard will be decided again"
            else:
                how = "the hazard's state was set by another attempt and is left to that attempt"
            if t is not None:
                if getattr(t, "warned_before", None) == rec["state"]:
                    t.warned_before = rec["before"]
                t.undelivered = getattr(t, "undelivered", 0) + 1
                t.retry_after = now + (10.0 if t.undelivered >= 3 else 0.0)
            if rec["region"] in self.warned_regions:
                self.warned_regions.remove(rec["region"])
            dep = self._uncover(aid)                        # v9.5 G
            self.n["undelivered"] = self.n.get("undelivered", 0) + 1
            self._write({"kind": "delivery", "ptrack": pid, "attempt": aid, "status": status,
                         "result": "NOT delivered: " + how, "coverage_taken_back_from": dep}, now)

    def _uncover(self, aid):
        """v9.5 G: attempt `aid` was not delivered. Every coverage that came from ITS region is taken back: on live
        identities, on identities in the revival cache, and in the copies that could restore it later.
        -> ids of the tracks that are no longer covered."""
        freed = []
        for t in list(self.tracks) + [dd[0] for dd in self.dead]:
            if getattr(t, "cover_src", None) == aid:
                t.cover_src = None
                if t.warned is not None and str(t.warned[2]).startswith("covered by a region"):
                    t.warned = None
                    freed.append(t.id)
            if getattr(t, "before_src", None) == aid:
                t.before_src = None
                b = getattr(t, "warned_before", None)
                if b is not None and str(b[2]).startswith("covered by a region"):
                    t.warned_before = None
        for r in self.attempts.values():
            if r.get("before_src") == aid:
                r["before"], r["before_src"] = None, None
                if r["ptrack"] not in freed:
                    freed.append(r["ptrack"])
        if freed:
            self.n["coverage_revoked"] = self.n.get("coverage_revoked", 0) + len(freed)
        return freed

    def _say(self, kind, t, cum, now, reason):
        before = t.warned
        t.warned_before = before
        # v9.4 C: if what would be restored is a coverage inherited from the existing filter, remember from which alert
        t.before_bid = getattr(t, "cover_bid", None) if (before is not None and "baseline" in str(before[2])) else None
        # v9.5 G: ... or a coverage inherited from another attempt's region that is still undelivered
        t.before_src = (getattr(t, "cover_src", None)
                        if (before is not None and str(before[2]).startswith("covered by a region")) else None)
        t.warned = (now, t.z_now(), kind)
        t.warn_box, t.warn_ref = [float(v) for v in t.box_now(cum)], tuple(cum)      # v9.13 C4: its extent when warned
        t.urgent_streak = 0
        self.last_say = now
        self.n[kind] += 1
        if t.inside_region is not None:
            self.n["swallow_kept_apart"] += 1
        d = {"kind": kind, "ptrack": t.id, "z": round(t.z_now(), 3), "box": [int(v) for v in t.box_now(cum)],
             "reason": reason, "age_s": round(now - t.first_t, 2), "depth_age_s": round(self._age, 3), "link": t.link, "inside_region": t.inside_region}
        self.decisions.append((now, kind, t.id, t.z_now(), d["box"], reason))
        region = [now, list(d["box"]), tuple(cum), t.z_now(), 0.0, [cum[0], cum[0], cum[1], cum[1]]]
        if self.require_ack and not self.speech_ok:
            # the voice is off: nothing is heard. Logged, marked unspoken; not a warned region.
            t.warned = (now, t.z_now(), "unspoken:" + kind)
            d["delivery"] = "unspoken (voice muted or off)"
        elif self.require_ack:
            self.say_seq += 1                               # v9.5 A: this request's own number
            region.append(self.say_seq)                     # v9.5 G: the region knows which attempt it came from
            self.warned_regions.append(region)                                           # v9.1 H2
            rec = {"attempt": self.say_seq, "ptrack": t.id, "kind": kind, "state": t.warned, "before": before,
                   "before_bid": t.before_bid, "before_src": t.before_src, "t": now, "region": region,
                   "box": list(d["box"]), "z": t.z_now()}
            self.attempts[self.say_seq] = rec
            self.pending[t.id] = rec                        # an earlier unsettled attempt stays in self.attempts
            d["delivery"] = "pending"
            d["attempt"] = self.say_seq
        else:                                             # shadow mode: bookkeeping only, as before
            self.warned_regions.append(region)                                           # v9.1 H2
            self._area_note(d["box"], t.z_now(), now)                                    # v9.1 A1
            d["delivery"] = "shadow"
            t.warn_heard = t.warned                          # v9.13 C4 (shadow mode has no speech reports)
        self._write(d, now)
        return d

    def _write(self, d, now):
        if self.log:
            self.log.write(json.dumps(dict({"wall": self.wall(), "t": round(now, 3)}, **d)) + "\n")

    def summary(self):
        return ("hazard shadow: " + ", ".join(f"{k} {v}" for k, v in self.n.items())
                + f", proposals outside the filter's in-path rule {self.n_path_rejected}; identity "
                + ", ".join(f"{k} {v}" for k, v in self.ids.items()))

    def close(self):
        if self.log:
            self.log.close()
        if self.idlog:
            self.idlog.close()
