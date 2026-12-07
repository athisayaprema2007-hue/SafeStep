#!/usr/bin/env python3
"""Build dev_v915 (SafeStep v9.15) from dev_v914 (read only). Three changes, one per finding of the independent
review of v9.14 (2026-11-22). Each is separately testable (tests/test_v915.py, groups S, T, Q).

S sensor timers   The repeat timers of the water and "very close" warnings were set when a phrase was REQUESTED - also
                  while the voice was off, and also when the request then failed. Live 2026-11-22 22:39: probe wet,
                  voice switched on, warning 9.7 s later. Now: nothing is requested and no timer runs while the voice
                  is off; the timer of a request that was not delivered (cut, dropped, failed) is released for a
                  bounded number of prompt retries; a new wet / near episode is a new first warning (with a floor so
                  that a flickering reading cannot flood the voice).
T tracking        The matching gate compared a new piece only with the MEDIAN of a track's last five foot points and
                  depths. For a steadily moving object the median lags; the piece was then taken as "part of" the old
                  track, which keeps the track alive without updating it, and soon a new identity (and a new first
                  warning) was created. Now a LIVE track whose last matched steps show one steady movement is also
                  compared with where that movement puts it now. The gate sizes are unchanged.
Q queue           The waiting allowance of a queued obstacle warning counted only the most recently finished warning,
                  so a third valid warning expired behind two others. Now everything of warning priority or above
                  that occupied the voice while it waited is counted (bounded: 8 s). The check that the obstruction
                  is still being seen, made when its turn comes, is unchanged."""
import os
import shutil

D = os.path.expanduser("~/safestep/dev_v915")
SRC = os.path.expanduser("~/safestep/dev_v914")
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


def edit(path, old, new, count=1):
    p = os.path.join(D, path)
    s = open(p).read()
    n = s.count(old)
    assert n == count, f"{path}: anchor found {n} times, expected {count}:\n{old[:160]}"
    open(p, "w").write(s.replace(old, new))


def edit_between(path, start, end, new):
    """Replace everything from the (unique) text `start` up to, not including, the next `end`."""
    p = os.path.join(D, path)
    s = open(p).read()
    assert s.count(start) == 1, f"{path}: start anchor found {s.count(start)} times:\n{start[:160]}"
    i = s.index(start)
    j = s.index(end, i + len(start))
    open(p, "w").write(s[:i] + new + s[j:])


# =================================================================== names of the build (no behaviour)
edit("start.sh", "# SafeStep dev_v914 (NOT VALIDATED)", "# SafeStep dev_v915 (NOT VALIDATED)")
edit("start.sh", "L=$HOME/safestep/logs/v914_$(date", "L=$HOME/safestep/logs/v915_$(date")
edit(os.path.join("tests", "run_tests.sh"), "OUT=${2:-$HOME/safestep/checks/audit_v914/after}",
     "OUT=${2:-$HOME/safestep/checks/audit_v915/after}")
edit(os.path.join("historical", "README.txt"), "historical/ - NOT PART OF dev_v914", "historical/ - NOT PART OF dev_v915")
edit("detect_demo.py", 'VERSION_LABEL = ("SafeStep v9.14 DEV (v9.13 + ',
     'VERSION_LABEL = ("SafeStep v9.15 DEV (v9.14 + sensor timers follow delivery, steady-motion matching, queue wait '
     'counts all warnings; v9.13 + ')

# =================================================================== S: sensor warning timers follow delivery
edit_between("detect_demo.py", "def sensor_speech(", "def sensor_still(", '''def sensor_speech(sensors, now, said, near_gap=5.0, water_gap=10.0, voice_off=False, retry_gap=0.4, max_retry=3,
                  water_floor=1.5, near_floor=3.0):
    """v9.11 C: what the ESP32 sensors give to say right now -> [(text, key, log line)]. Kept apart from the camera
    warnings (no fusion). A wet water probe first, then every sensor reading closer than its near limit. Unknown,
    stale or disconnected readings give nothing (they are not "clear").
    v9.15 S: the repeat timer follows DELIVERY, not the request. `said` holds, per key (water / sensor label):
      said[key]          when the phrase was last requested in the current episode (absent = not yet)
      said["res:"+key]   speech reports [[request number, status], ...] put there by the caller's on_result
      said["att:"+key]   number of the last request;  said["fail:"+key] consecutive undelivered requests
      said["retry:"+key] an undelivered request may be repeated after retry_gap (at most max_retry in a row)
      said["last:"+key]  last request of the episode that ended (floor against a flickering reading)
    * voice off (text None in the result): the line is only logged, nothing is requested and no timer runs, so the
      warning is due at once when the voice comes back;
    * a request that was not delivered (cut, dropped, failed) does not use up the 5 s / 10 s interval;
    * the reading going away ends the episode: when it comes back it is a new first warning, but not sooner than
      water_floor / near_floor after the last request (bounded, so a flickering reading cannot flood the voice).
    The numbers retry_gap, max_retry and the floors are TENTATIVE (chosen, not measured)."""
    out = []
    active = {}
    if sensors.water():
        active["water"] = ("Water detected. Please pause.", "SENSOR WATER (probe wet)", water_gap, water_floor)
    for label, mm in sensors.near():
        active.setdefault(label, (f"Very close, {label} sensor.", f"SENSOR NEAR {label} {mm} mm", near_gap, near_floor))
    for k in [k for k in list(said) if ":" not in k and k not in active]:          # episodes that have ended
        said["last:" + k] = said.pop(k)
        for pre in ("res:", "att:", "retry:", "fail:", "log:"):
            said.pop(pre + k, None)
    for k, (text, log, gap, floor) in active.items():
        final = [st for a, st in said.pop("res:" + k, []) if a == said.get("att:" + k) and st != "started"]
        if final:
            if final[-1] == "completed":
                said["fail:" + k] = 0
                said.pop("retry:" + k, None)
            else:
                said["fail:" + k] = said.get("fail:" + k, 0) + 1
                if said["fail:" + k] <= max_retry:
                    said["retry:" + k] = True
        if voice_off:
            if now - said.get("log:" + k, -1e9) > gap:
                said["log:" + k] = now
                out.append((None, k, log + " (voice off: not requested, no timer used)"))
            continue
        last = said.get(k)
        if last is None:
            due = now - said.get("last:" + k, -1e9) >= floor
        elif said.get("retry:" + k):
            due = now - last >= retry_gap
        else:
            due = now - last > gap
            if due:
                said["fail:" + k] = 0                    # an ordinary repeat starts a fresh count
        if due:
            said.pop("retry:" + k, None)
            said[k] = now
            said["seq:"] = said.get("seq:", 0) + 1
            said["att:" + k] = said["seq:"]
            out.append((text, k, log))
    return out


''')

edit_between("detect_demo.py", "            for s_text, s_key, s_log in sensor_speech(", "        problems = update_degraded(mono)",
             '''            # v9.15 S: nothing is requested while the voice is off, and every request reports back (res:<key>)
            for s_text, s_key, s_log in sensor_speech(sensors, mono, sensor_near_said,
                                                      voice_off=speaker.muted or not speaker.enabled):
                print(f"{ts()} {s_log}", flush=True)
                if s_text is None:
                    continue
                speaker.say(s_text, priority=PRIO_URGENT,                                       # v9.13 C1
                            still_valid=finish_once_started(lambda k=s_key: sensor_still(sensors, k)),
                            on_result=lambda st, k=s_key, a=sensor_near_said.get("att:" + s_key), dd=sensor_near_said:
                            dd.setdefault("res:" + k, []).append([a, st]))
''')

# =================================================================== Q: the wait behind ALL earlier warnings counts
edit_between("detect_demo.py", '            wb = getattr(self, "warn_busy", (0.0, 0.0))\n', "            if age - min(waited, 4.0) > (",
             '''            # v9.15 Q: ALL the time the voice was occupied by something of warning priority or above while this
            # warning waited (v9.7 counted only the most recently finished warning, so a third valid warning expired)
            _now = time.monotonic()
            waited = (sum(max(0.0, min(_e, _now) - max(_s, t_enq)) for _s, _e in getattr(self, "warn_busy_log", []))
                      if (priority >= PRIO_WARNING and protect_s > 0) else 0.0)         # obstacle warnings only
''')
edit("detect_demo.py", "            if age - min(waited, 4.0) > (", "            if age - min(waited, 8.0) > (")
edit("detect_demo.py",
     '''            if priority >= PRIO_WARNING and protect_s > 0:
                self.warn_busy = (t_start, time.monotonic())     # v9.7 Q3: when an obstacle warning occupied the voice''',
     '''            if priority >= PRIO_WARNING:
                self.warn_busy = (t_start, time.monotonic())     # v9.7 Q3: when a warning occupied the voice
                self.warn_busy_log = (getattr(self, "warn_busy_log", []) + [self.warn_busy])[-8:]      # v9.15 Q''')

# =================================================================== T: a steadily moving track is matched where it is now
edit("hazard_layer.py", '''    def z_med(self):
        zs = sorted(z for _, z in self.z[-5:])
        return zs[len(zs) // 2]
''', '''    def z_med(self):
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
''')

edit_between("hazard_layer.py", "    def _gate(self, p, t, cum):", "    def _associate(", '''    def _gate(self, p, t, cum, live=False):
        """(ok, score, du, dz): foot-point distance and depth ratio between a piece and a track.
        v9.15 T: for a LIVE track that is steadily moving (PTrack.moving_ref / z_trend) the piece may also be at the
        place / depth that movement puts the track now. The gate sizes are the same; the median of the last matched
        points lags a moving object by up to two steps, which made one moving object several identities."""
        tb = t.box_now(cum)
        fp, ft = self._foot(p["box"]), t.foot_med(cum)
        # v9.2 F1: the foot POINT, as documented. Only the horizontal distance was used, so two objects at the same
        # x and depth but far apart vertically were one identity (and the second inherited the first one's warning).
        du = ((fp[0] - ft[0]) ** 2 + (fp[1] - ft[1]) ** 2) ** 0.5
        dz = abs(p["z"] - t.z_med()) / max(1e-3, t.z_med())
        if live:
            mv, zt = t.moving_ref(cum), t.z_trend()
            if mv is not None:
                du = min(du, ((fp[0] - mv[0]) ** 2 + (fp[1] - mv[1]) ** 2) ** 0.5)
            if zt is not None:
                dz = min(dz, abs(p["z"] - zt) / max(1e-3, zt))
        g = max(self.gate_px, self.gate_wfrac * (tb[2] - tb[0]))
        return du <= g and dz <= self.gate_z, du / g + dz / self.gate_z, du, dz

''')
edit("hazard_layer.py", '''            for t in self.tracks:
                ok, sc, du, dz = self._gate(p, t, cum)
                if ok and t.person_maps >= 2 and not p_on:''', '''            for t in self.tracks:
                ok, sc, du, dz = self._gate(p, t, cum, live=True)                         # v9.15 T
                if ok and t.person_maps >= 2 and not p_on:''')

print(f"{OWN}: built from {PREV}; sensor timers follow delivery, steady-motion matching, queue wait counts all warnings")
