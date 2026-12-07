#!/usr/bin/env python3
"""Build dev_v911 (SafeStep v9.11) from dev_v910 (read only). Owner's instruction 2026-11-22: trace the actual failures
to their cause and fix them. Each change below answers one traced cause (see TRACE_V911.md). Rebuildable.

A in-path   Missed / flickering object at the edge of the route. Traced in the logs of six live rounds: the object on
            the left was proposed on 99-100 % of the depth maps, but the hazard layer's in-path rule accepted it on
            0-12 % of them (it covers 17-23 % of the corridor width; the rule needs 25 %), so its track never lived
            long enough to be decided, or was warned in one round and not in the next. The warning filter has had
            enter/stay hysteresis since v7; the hazard layer applied only the ENTER rule to every single map.
            Now: a piece that belongs to an identity the layer already tracks stays in the path by the filter's STAY
            rule (base centre inside the corridor, or >= 15 % of its width). The ENTER rule is unchanged.
B urgent    False "Warning," after unmute (live 2026-11-15 21:39). The "nearer than the obstruction warned at this
            bearing" rule read the depth of another track's decision that was made while muted and never spoken.
            Now: a decision that was only made unspoken is not a warning to compare with.
C sensors   Sensor integration. The ESP32's readings reached the screen and the log but were spoken only with an
            opt-in flag that the supervisor never passed, and the water probe was not spoken at all (its state is in
            the feed: alert WATER / water 1). Now: the supervisor passes --sensor-voice with --sensors; a wet probe is
            spoken as an urgent "Water detected. Please pause." (at most every 10 s while wet); "Very close, <side>
            sensor." as before (every 5 s). Unknown / stale / disconnected readings say nothing, as before.
Not in this build (traced, not fixed): the small object ahead dropping out of the PROPOSALS when the fitted floor plane
jumps; metres and clearance; Buddy with the microphone."""
import os
import shutil

D = os.path.expanduser("~/safestep/dev_v911")
SRC = os.path.expanduser("~/safestep/dev_v910")
OWN, PREV = os.path.basename(D), os.path.basename(SRC)

if not os.path.isdir(D):
    def _skip(d, names):
        if os.path.realpath(d) == os.path.realpath(os.path.join(SRC, "logs")):
            return names
        return [n for n in names if n == "__pycache__" or n.endswith(".pyc")]
    shutil.copytree(SRC, D, symlinks=True, ignore=_skip)
for _f in ("detect_demo.py", "hazard_layer.py", "supervisor.py", "voice_cache.py", "start.sh",
           os.path.join("tests", "run_tests.sh"), os.path.join("historical", "README.txt")):
    shutil.copy2(os.path.join(SRC, _f), os.path.join(D, _f))
os.makedirs(os.path.join(D, "historical", "docs"), exist_ok=True)
for _f in ("README_V910_REVIEW.md", "SHA256SUMS_v910.txt"):
    if os.path.exists(os.path.join(D, _f)):
        shutil.move(os.path.join(D, _f), os.path.join(D, "historical", "docs", _f))


def edit(path, old, new, count=1):
    p = os.path.join(D, path)
    s = open(p).read()
    n = s.count(old)
    assert n == count, f"{path}: anchor found {n} times, expected {count}:\n{old[:160]}"
    open(p, "w").write(s.replace(old, new))


# =================================================================== names of the build (no behaviour)
edit("start.sh", "# SafeStep dev_v910 (NOT VALIDATED)", "# SafeStep dev_v911 (NOT VALIDATED)")
edit("start.sh", "L=$HOME/safestep/logs/v910_$(date", "L=$HOME/safestep/logs/v911_$(date")
edit(os.path.join("tests", "run_tests.sh"), "OUT=${2:-$HOME/safestep/checks/audit_v910/after}",
     "OUT=${2:-$HOME/safestep/checks/audit_v911/after}")
edit(os.path.join("historical", "README.txt"), "historical/ - NOT PART OF dev_v910", "historical/ - NOT PART OF dev_v911")
edit("detect_demo.py", 'VERSION_LABEL = ("SafeStep v9.10 DEV (v9.9 + a player that already exited keeps its own result when mute follows; ',
     'VERSION_LABEL = ("SafeStep v9.11 DEV (v9.10 + in-path hysteresis in the hazard layer, no urgent from unspoken '
     'decisions, sensor and water-probe speech; a player that already exited keeps its own result when mute follows; ')

# =================================================================== A: in-path hysteresis in the hazard layer
edit("hazard_layer.py", '''                keep = [p for p in props if self.in_path(p["box"])]
                self.n_path_rejected += len(props) - len(keep)
                props = keep
            elif self.path_test is not None:''', '''                # v9.11 A: ENTER by the in-path rule (unchanged); a piece of an identity that is already tracked
                # STAYS by the warning filter's stay rule. Without this the rule was applied afresh to every map and
                # an object at the edge of the route flipped in and out (live: proposed on 100 % of the maps,
                # accepted on 0-12 %).
                keep = [p for p in props if self.in_path(p["box"]) or self._stays_in_path(p, latest["shift"])]
                self.n_path_rejected += len(props) - len(keep)
                props = keep
            elif self.path_test is not None:''')
edit("hazard_layer.py", '''    @staticmethod
    def _vshare(a, b):''', '''    def _stays_in_path(self, p, cum):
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
    def _vshare(a, b):''')

# =================================================================== B: an unspoken decision is not a warning
edit("hazard_layer.py", '''            if t.warned is not None:
                self.warned_dead.append({"t": now, "box": t.box_now(cum), "cum": tuple(cum), "zw": t.warned[1],''',
     '''            if t.warned is not None and not str(t.warned[2]).startswith("unspoken"):     # v9.11 B: never spoken
                self.warned_dead.append({"t": now, "box": t.box_now(cum), "cum": tuple(cum), "zw": t.warned[1],''')
edit("hazard_layer.py", '''                           for o in self.tracks if o is not t and o.warned is not None and o.person_maps == 0]''',
     '''                           for o in self.tracks if o is not t and o.warned is not None and o.person_maps == 0
                           and not str(o.warned[2]).startswith("unspoken")]                  # v9.11 B''')

# =================================================================== C: sensors and the water probe are spoken
edit("detect_demo.py", '''        self.alert = st.get("alert") if st else None
''', '''        self.alert = st.get("alert") if st else None
        # v9.11 C: the water probe (feed: water 1 / alert WATER). Only with a live link: stale data says nothing.
        self.wet = bool(st) and self.link == "ok" and (st.get("water") == 1 or st.get("alert") == "WATER")
''')
edit("detect_demo.py", '''    def problems(self):
        """Degraded-mode reasons as {stable key: text}.''', '''    def water(self):
        """v9.11 C: True while the ESP32 reports its water probe wet over a live link. False is NOT "dry ground":
        the probe senses only where it touches, and no data means unknown."""
        return bool(getattr(self, "wet", False))

    def problems(self):
        """Degraded-mode reasons as {stable key: text}.''')
edit("detect_demo.py", '''def finish_once_started(still_valid):''', '''def sensor_speech(sensors, now, said, near_gap=5.0, water_gap=10.0):
    """v9.11 C: what the ESP32 sensors give to say right now -> [(text, key, log line)]. Kept apart from the camera
    warnings (no fusion). A wet water probe first, then every sensor reading closer than its near limit; each at
    most once per gap. Unknown, stale or disconnected readings give nothing (they are not "clear")."""
    out = []
    if sensors.water() and now - said.get("water", -1e9) > water_gap:
        said["water"] = now
        out.append(("Water detected. Please pause.", "water", "SENSOR WATER (probe wet)"))
    for label, mm in sensors.near():
        if now - said.get(label, -1e9) > near_gap:
            said[label] = now
            out.append((f"Very close, {label} sensor.", label, f"SENSOR NEAR {label} {mm} mm"))
    return out


def sensor_still(sensors, key):
    """Is what a queued sensor phrase is about still true (else the phrase is dropped before it starts)?"""
    return sensors.water() if key == "water" else any(lb == key for lb, _ in sensors.near())


def finish_once_started(still_valid):''')
edit("detect_demo.py", '''            for label, mm in sensors.near():
                if mono - sensor_near_said.get(label, -1e9) > 5.0:
                    sensor_near_said[label] = mono
                    print(f"{ts()} SENSOR NEAR {label} {mm} mm", flush=True)
                    speaker.say(f"Very close, {label} sensor.", priority=PRIO_URGENT,
                                still_valid=lambda lb=label: any(l == lb for l, _ in sensors.near()))''',
     '''            for s_text, s_key, s_log in sensor_speech(sensors, mono, sensor_near_said):     # v9.11 C: + water probe
                print(f"{ts()} {s_log}", flush=True)
                speaker.say(s_text, priority=PRIO_URGENT, still_valid=lambda k=s_key: sensor_still(sensors, k))''')
edit("supervisor.py", '''+ ([] if a.no_sensors else ["--sensors"])''',
     '''+ ([] if a.no_sensors else ["--sensors", "--sensor-voice"])      # v9.11 C: sensor readings are spoken''')
edit("voice_cache.py", '''             [f"Very close, {s} sensor." for s in ("left", "right", "front", "back")]''',
     '''             [f"Very close, {s} sensor." for s in ("left", "right", "front", "back")] + \\
             ["Water detected. Please pause."]                                              # v9.11 C''')

print(f"{OWN}: built from {PREV}; in-path hysteresis, no urgent from unspoken decisions, sensor and water speech")
