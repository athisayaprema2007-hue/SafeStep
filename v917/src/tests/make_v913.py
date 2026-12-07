#!/usr/bin/env python3
"""Build dev_v913 (SafeStep v9.13) from dev_v912 (read only). Owner's instruction 2026-11-22 after the physical session
and the one camera picture. Six small changes, each labelled and separately testable (tests/test_v913.py); finding 7
(low hazards, the cable) is investigated, not changed here. Rebuildable. No detection threshold of the depth layer
is changed.

C1 finish     A started SENSOR warning and a started EXISTING-FILTER warning play to their end, like hazard-layer
              warnings since v9.6 (live 2026-11-22: "very close" cut at 1.1-1.5 s of 2.3 s; "Obstacle on your right"
              cut at 1.31 s). Mute, a higher-priority warning, explicit stop and the playback limit still end them; a
              queued one whose cause has gone is still dropped before it starts.
C2 unspoken   An existing-filter alert that was never spoken (voice off) no longer counts as "a filter warning at the
              same place": it is removed from the hazard layer's recent-alert list (live 18:33: the hazard track on
              the right was "covered" by an alert nobody had heard).
C3 status     An obstacle warning waiting behind a playing message that is NOT an obstacle warning takes over at
              once. (Live 18:52: the warning was queued in the instant the long "not fully working" sentence was
              being started, the interrupt in say() missed it, it waited 3.97 s and expired.)
C4 fragments  Repeats while something moves. Traced in round G: the far furniture, already warned, was hidden by the
              person; its visible FRAGMENTS (other outline, other foot point) became new identities and were warned
              again as "left" / "right". Now a piece that lies inside the last extent of a warned identity (live, or
              dropped out <= 10 s ago with the camera still), at its depth, not nearer and not standing lower, is a
              fragment of it: it keeps that identity alive and is not a new obstacle. A piece that is nearer or
              stands lower (in front) is still a new object. So is a piece that appears while the warned identity
              is itself seen whole: that is something ADDED next to it (a new adjacent object), not a fragment.
C5 route edge A piece at the EDGE of the route is classified from the MEDIAN of its coverage over the last 3 s (at
              least 3 depth maps), not from one map. The enter threshold (25 % of the route width, base centre
              inside) is unchanged; v9.11's stay rule for tracked identities is kept. Side furniture that stays
              under the threshold is then consistently outside; a corner that protrudes past it is consistently in.
              The route outline itself is NOT changed here (it is wider than the real floor strip: see the report).
C6 urgency    "Urgent" only from the SAME identity's own history (clearly nearer than when it was last warned). The
              rule "nearer than another obstruction warned at this bearing" no longer raises urgency: such a piece
              gets an ordinary first warning."""
import os
import shutil

D = os.path.expanduser("~/safestep/dev_v913")
SRC = os.path.expanduser("~/safestep/dev_v912")
OWN, PREV = os.path.basename(D), os.path.basename(SRC)

if not os.path.isdir(D):
    def _skip(d, names):
        if os.path.realpath(d) == os.path.realpath(os.path.join(SRC, "logs")):
            return names
        return [n for n in names if n == "__pycache__" or n.endswith(".pyc")]
    shutil.copytree(SRC, D, symlinks=True, ignore=_skip)
for _f in ("detect_demo.py", "hazard_layer.py", "start.sh", os.path.join("tests", "run_tests.sh"),
           os.path.join("historical", "README.txt"), os.path.join("tests", "test_v911.py"),
           os.path.join("tests", "test_live_v96.py"), os.path.join("tests", "test_identity_v82.py"),
           os.path.join("tests", "test_area_v91.py")):
    shutil.copy2(os.path.join(SRC, _f), os.path.join(D, _f))
# requirements_open_v911.py measured "the left object must be warned in every round". The picture of 2026-11-22
# showed that object is the TV stand at the side of the strip: the requirement was wrong. Set aside, replaced by
# tests/measure_v913.py.
_old = os.path.join(D, "tests", "requirements_open_v911.py")
if os.path.exists(_old):
    os.makedirs(os.path.join(D, "historical", "tests"), exist_ok=True)
    shutil.move(_old, os.path.join(D, "historical", "tests", "requirements_open_v911.py"))


def edit(path, old, new, count=1):
    p = os.path.join(D, path)
    s = open(p).read()
    n = s.count(old)
    assert n == count, f"{path}: anchor found {n} times, expected {count}:\n{old[:160]}"
    open(p, "w").write(s.replace(old, new))


# =================================================================== names of the build (no behaviour)
edit("start.sh", "# SafeStep dev_v912 (NOT VALIDATED)", "# SafeStep dev_v913 (NOT VALIDATED)")
edit("start.sh", "L=$HOME/safestep/logs/v912_$(date", "L=$HOME/safestep/logs/v913_$(date")
edit(os.path.join("tests", "run_tests.sh"), "OUT=${2:-$HOME/safestep/checks/audit_v912/after}",
     "OUT=${2:-$HOME/safestep/checks/audit_v913/after}")
edit(os.path.join("historical", "README.txt"), "historical/ - NOT PART OF dev_v912", "historical/ - NOT PART OF dev_v913")
edit("detect_demo.py", 'VERSION_LABEL = ("SafeStep v9.12 DEV (v9.11 + steadier floor plane while the camera is still; ',
     'VERSION_LABEL = ("SafeStep v9.13 DEV (v9.12 + started sensor/filter warnings finish, unspoken alerts cover nothing, '
     'fragments of a warned identity, steady route-edge rule, urgency from the same identity only; steadier floor plane '
     'while the camera is still; ')

# =================================================================== C1: started sensor / existing-filter warnings finish
edit("detect_demo.py", '''            speaker.say(text, still_valid=lambda tid=alert.id: flt.is_active(tid), priority=PRIO_WARNING,''',
     '''            speaker.say(text, still_valid=finish_once_started(lambda tid=alert.id: flt.is_active(tid)),   # v9.13 C1
                        priority=PRIO_WARNING,''')
edit("detect_demo.py", '''                speaker.say(s_text, priority=PRIO_URGENT, still_valid=lambda k=s_key: sensor_still(sensors, k))''',
     '''                speaker.say(s_text, priority=PRIO_URGENT,                                       # v9.13 C1
                            still_valid=finish_once_started(lambda k=s_key: sensor_still(sensors, k)))''')

# =================================================================== C2: an unspoken alert covers nothing
edit("hazard_layer.py", '''        elif result == "unspoken" and self.require_ack:
''', '''        elif result == "unspoken" and self.require_ack:
            # v9.13 C2: nobody heard that alert. It must not serve as "a filter warning at the same place" for a
            # hazard-layer track that is confirmed a moment later.
            self.recent_alerts = [a for a in self.recent_alerts if not (len(a) > 3 and a[3] == bid)]
''')

# =================================================================== C3: status speech does not hold an obstacle warning
edit("detect_demo.py", '''            if protect_s and played >= protect_eff:
                # protection over: a HIGHER-priority warning that is waiting takes over. v9.7 Q2: an equal-priority''',
     '''            if not protect_s and priority <= PRIO_WARNING:
                # v9.13 C3: what is playing is NOT an obstacle warning (status, degraded part, Buddy). An obstacle
                # warning that is waiting takes over at once. say() does this when the warning arrives, but misses it
                # when it arrives in the instant this message is being started (2026-11-22: waited 3.97 s, expired).
                with self.cv:
                    waiting = [it for it in self.items if it[0] >= PRIO_WARNING and it[0] >= priority and it[5] > 0
                               and time.monotonic() - it[1] <= self.max_age and it[4]()]
                if waiting:
                    self._cancel_current("replaced")
                    self.replaced += 1
                    self.log.append(("replaced", text))
                    print(f"{ts()} speech ended after {played:.2f} s for a waiting obstacle warning: {text}", flush=True)
                    break
            if protect_s and played >= protect_eff:
                # protection over: a HIGHER-priority warning that is waiting takes over. v9.7 Q2: an equal-priority''')

# =================================================================== C4: fragments of a warned identity
edit("hazard_layer.py", '''        self.ids = {"assigned": 0, "merged_view": 0, "part_of": 0, "revived": 0, "born": 0, "died": 0}''',
     '''        self.ids = {"assigned": 0, "merged_view": 0, "part_of": 0, "revived": 0, "born": 0, "died": 0, "fragment": 0}
        self._edge = {}                    # v9.13 C5: recent coverage of pieces at the edge of the route''')
edit("hazard_layer.py", '''            # merged view of >= 2 live tracks?
            spans = merged.get(i, [])''', '''            # v9.13 C4: a FRAGMENT of an identity that was already warned (its outline changed because something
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
            spans = merged.get(i, [])''')
edit("hazard_layer.py", '''    def _stays_in_path(self, p, cum):''', '''    def _fragment_of(self, p, cum, now, whole=(), inside=0.6, lower=0.05):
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

    def _stays_in_path(self, p, cum):''')

edit("hazard_layer.py", '''        t.warned = (now, t.z_now(), kind)
        t.urgent_streak = 0''', '''        t.warned = (now, t.z_now(), kind)
        t.warn_box, t.warn_ref = [float(v) for v in t.box_now(cum)], tuple(cum)      # v9.13 C4: its extent when warned
        t.urgent_streak = 0''')

edit("hazard_layer.py", '''            if delivered:
                self.n["delivered"] = self.n.get("delivered", 0) + 1''', '''            if delivered:
                _t = next((x for x in self.tracks if x.id == pid), None) or \
                    next((q[0] for q in self.dead if q[0].id == pid), None)
                if _t is not None and _t.warned == rec["state"]:
                    _t.warn_heard = rec["state"]             # v9.13 C4: THIS warned state was delivered
                self.n["delivered"] = self.n.get("delivered", 0) + 1''')
edit("hazard_layer.py", '''            d["delivery"] = "shadow"''', '''            d["delivery"] = "shadow"
            t.warn_heard = t.warned                          # v9.13 C4 (shadow mode has no speech reports)''')

edit("hazard_layer.py", '''        alive_seen = set(matched)
''', '''        alive_seen = set(matched)
        # v9.13 C4: warned identities that are seen WHOLE on this map (their own piece covers their warned extent)
        whole = set()
        for _tid, _i in matched.items():
            _t = next((x for x in self.tracks if x.id == _tid), None)
            _wb = getattr(_t, "warn_box", None) if _t is not None else None
            if _wb is not None:
                _wbs = _shift(_wb, cum[0] - _t.warn_ref[0], cum[1] - _t.warn_ref[1])
                if _inter(props[_i]["box"], _wbs) >= 0.6 * _area(_wbs):
                    whole.add(_tid)
''')

# =================================================================== C5: steady classification at the edge of the route
edit("hazard_layer.py", '''                keep = [p for p in props if self.in_path(p["box"]) or self._stays_in_path(p, latest["shift"])]''',
     '''                keep = [p for p in props if self._enters_path(p, now) or self._stays_in_path(p, latest["shift"])]''')
edit("hazard_layer.py", '''    def in_path(self, box):
        c = self.corridor''', '''    def _enters_path(self, p, now, keep_s=3.0, need=3, cell=48.0):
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
        c = self.corridor''')

# =================================================================== C6: urgency only from the same identity
edit("hazard_layer.py", '''            if near_prev is not None:
                out.append(self._say("urgent", t, cum, now, "nearer than the obstruction warned at this bearing %.1f s "
                                     "ago (%.2f vs %.2f; identity not kept)" % (now - near_prev["t"], t.z_now(),
                                                                                near_prev["zw"])))''',
     '''            if near_prev is not None:
                # v9.13 C6 (owner 2026-11-22): this is ANOTHER obstruction's earlier warning, not this one's history.
                # It gives an ordinary first warning; "urgent" comes only from the same identity (step 6 below).
                out.append(self._say("new", t, cum, now, "nearer than another obstruction warned at this bearing %.1f s "
                                     "ago (%.2f vs %.2f): first warning, not urgent" % (now - near_prev["t"], t.z_now(),
                                                                                         near_prev["zw"])))''')

# =================================================================== a test whose EXPECTATION was the old urgency rule
edit(os.path.join("tests", "test_v911.py"), '''    check("N2 control: the farther one WAS spoken and delivered; the nearer one at the same bearing is still urgent",
          bool(nearer) and nearer[0][1] == "urgent", ev)''',
     '''    # v9.13: the expectation was "urgent". Owner 2026-11-22: urgency only from the same object's own history, never
    # from another object's earlier distance. Same scenario; the nearer one now gets an ordinary first warning.
    check("N2 (policy changed in v9.13) the farther one WAS spoken and delivered; the nearer one at the same bearing "
          "gets a first warning ('new'), not urgent", bool(nearer) and nearer[0][1] == "new", ev)''')

# Older tests whose EXPECTATION is changed by the owner's decisions of 2026-11-22 (scenario unchanged in every case):
#   test_live_v96.py K7        "only the hazard-layer call opts in to finish-once-started" -> C1 adds two more callers
#   test_identity_v82.py I13   one object walked up to with blind gaps: its identity breaks, and the second decision used
#   test_area_v91.py A5        to be URGENT through the "nearer at this bearing" rule. C6 removes that rule (urgency only
#                              from the same identity). Both still get a SECOND WARNING; it is an ordinary one.
edit(os.path.join("tests", "test_live_v96.py"),
     '''    check("K7 the main loop's hazard-layer speech call opts in (and only that call)",
          i >= 0 and "finish_once_started(" in ctx and s.count("finish_once_started(") == 2, ctx[-200:])''',
     '''    # v9.13: was "... (and only that call)" with exactly 2 occurrences. C1 (owner 2026-11-22) opts in the sensor and the
    # existing-filter warnings as well: the definition plus three callers.
    check("K7 (changed in v9.13) the main loop's hazard-layer speech call opts in; so do the sensor and filter calls",
          i >= 0 and "finish_once_started(" in ctx and s.count("finish_once_started(") == 4, ctx[-200:])''')
edit(os.path.join("tests", "test_identity_v82.py"),
     '''      [o[1] for o in out13][:2] == ["new", "urgent"] and "new" not in [o[1] for o in out13][1:])''',
     '''      # v9.13 C6: the expectation was ["new", "urgent"] and no second NEW. Urgency now comes only from the same
      # identity's history; with the identity broken, the second decision is an ordinary warning (not silence).
      [o[1] for o in out13][:2] == ["new", "new"] and "urgent" not in [o[1] for o in out13])''')
edit(os.path.join("tests", "test_area_v91.py"),
     '''check("A5 covered regrouping that then comes clearly nearer -> URGENT", len(o) == 2 and o[1][1] == "urgent", o)''',
     '''# v9.13 C6: the expectation was URGENT (via the "nearer at this bearing" rule, another identity). Now a second, ordinary warning.
check("A5 (changed in v9.13) covered regrouping that then comes clearly nearer -> warned again (ordinary, not urgent)",
      len(o) == 2 and o[1][1] == "new", o)''')

# One more expectation of test_v911.py rested on the reading "the thing on the left is an obstacle that must be warned".
# The picture of 2026-11-22 showed it is the TV stand at the side of the strip, covering 17-23 % of the route width.
T = os.path.join("tests", "test_v911.py")
edit(T, """    check(f"L1 the object on the left, proposed on >= 90 % of the maps in {rounds_left} live rounds, is decided in "
          f"at least 4 of them", rounds_left >= 5 and tot_left >= 4, (tot_left, rounds_left, rows))""",
     """    # v9.13: this used to demand that the object on the left be decided in at least 4 rounds. It is side furniture
    # (picture of 2026-11-22). How consistently it is treated is measured in measure_v913.py, not asserted here.
    print(f"INFO L the side furniture on the left was decided in {tot_left} of {rounds_left} rounds", flush=True)""")
# (P1 of test_v911.py is NOT changed: its series reaches the threshold on half of its first maps, and the new rule also lets it
# in, once, and keeps it.)

print(f"{OWN}: built from {PREV}; C1 finish, C2 unspoken, C3 status, C4 fragments, C5 route edge, C6 urgency")
