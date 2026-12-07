#!/usr/bin/env python3
"""Build dev_v91 (Buddy single-voice interface + targeted tracking fixes) from the rc_v90 copy in ~/safestep/dev_v91.
Each edit asserts that its anchor exists exactly once, so a mismatch stops the build instead of half-patching.
Changes (cause in brackets, all found on 2026-11-15 in live sessions):
 S1 location + pause wording for every obstacle warning (both layers): "<subject> ahead. Please pause." /
    "<subject> on your left. Please pause." Never a movement instruction. [owner requirement: location vs. "move left";
    no route can be established without validated distance, so every warning asks to pause]
 S2 an interrupted status message is said again at most once per 30 s, and not if the same text is already queued
    ["Camera working again" was said 4 times in a row, 10:57]
 S3 the reason for quitting is logged (window key / signal) [10:56:51 the demo exited without a reason]
 H1 static-scene revival: a WARNED track that died <= 120 s ago is revived by a piece overlapping its old box when the
    camera stayed still and the old box region still LOOKS THE SAME (colour signature >= 0.85) [the far door region
    was re-decided NEW 8 times in 2.5 min, 11:13-11:15: pieces flicker with gaps of 13-33 s, beyond the 10 s revival]
 H2 a NEW candidate lying >= 60 % inside a region warned <= 10 s ago (either layer), and not clearly nearer than it,
    is covered (the wearer was just told and asked to pause) [hand near the lens: 5-6 warnings in 14 s]
 H3 a piece reaching the top of the image and filling >= 85 % of its height is not a floor obstruction for this layer
    (left to camera-health and the existing warnings) [hand right in front of the lens decided as an obstacle]
 G1 route_guidance.py: movement suggestions are DISABLED: body clearance cannot be measured (metric depth failed the
    tape check). The function always returns None with the reason; nothing speaks a direction."""
import os
import re

D = os.path.expanduser("~/safestep/dev_v91")


def edit(path, old, new, count=1):
    p = os.path.join(D, path)
    s = open(p).read()
    n = s.count(old)
    assert n == count, f"{path}: anchor found {n} times, expected {count}:\n{old[:120]}"
    open(p, "w").write(s.replace(old, new))


# ---------------------------------------------------------------- detect_demo.py
edit("detect_demo.py", 'VERSION_LABEL = ("SafeStep v9.0 RC (v7.6c warnings + depth-geometry hazard layer; new-layer speech OFF unless --hazard-speak) - NOT VALIDATED: "',
     'VERSION_LABEL = ("SafeStep v9.1 DEV (Buddy single voice; location + pause wording; v9.0 RC hazard layer + H1-H3; new-layer speech OFF unless --hazard-speak) - NOT VALIDATED: "')

edit("detect_demo.py", 'GENERIC = "Obstacle ahead"\n', '''GENERIC = "Obstacle ahead"


# v9.1 (owner 2026-11-15): say WHERE the obstruction is, never which way to move. No passable route can be established
# (body clearance needs validated distance), so every obstacle warning asks the wearer to pause.
def where_in_route(box, corridor, frame_w):
    """'ahead' when the base centre is in the middle third of the walking corridor at the base row, else 'left'/'right'."""
    cx, y = 0.5 * (box[0] + box[2]), box[3]
    left, right = corridor.span_at(y) if corridor is not None else (0.0, float(frame_w))
    third = max(1.0, right - left) / 3.0
    if cx < left + third:
        return "left"
    if cx > right - third:
        return "right"
    return "ahead"


def guidance_text(base, where):
    """'Obstacle ahead' / 'Possible obstacle: chair' / 'Possible step or stairs ahead' + where -> one fixed phrase."""
    if base.startswith("Possible obstacle: "):
        subject = "Possible " + base[len("Possible obstacle: "):]
    elif base.endswith(" ahead"):
        subject = base[:-len(" ahead")]
    else:
        subject = base
    return f"{subject} ahead. Please pause." if where == "ahead" else f"{subject} on your {where}. Please pause."
''')

# S1 at the two obstacle-warning call sites
edit("detect_demo.py", '''                        speaker.say(GENERIC, still_valid=lambda pid=hd["ptrack"]: hz.track_active(pid, time.monotonic()),''',
     '''                        speaker.say(guidance_text(GENERIC, where_in_route(hd["box"], corridor, frame.shape[1]))
                                    if args.location_wording else GENERIC,
                                    still_valid=lambda pid=hd["ptrack"]: hz.track_active(pid, time.monotonic()),''')
edit("detect_demo.py", '''            speaker.say(text, still_valid=lambda tid=alert.id: flt.is_active(tid), priority=PRIO_WARNING,
                        protect_s=OBSTACLE_PROTECT_S)''',
     '''            if args.location_wording:
                text = guidance_text(text, where_in_route(alert.box, corridor, frame.shape[1]))
            speaker.say(text, still_valid=lambda tid=alert.id: flt.is_active(tid), priority=PRIO_WARNING,
                        protect_s=OBSTACLE_PROTECT_S)''')
edit("detect_demo.py", '''    ap.add_argument("--hazard-speak", action="store_true",''',
     '''    ap.add_argument("--no-location-wording", dest="location_wording", action="store_false",
                    help="v9.1: say plain 'Obstacle ahead' instead of '<what> ahead / on your left / right. Please pause.'")
    ap.add_argument("--hazard-speak", action="store_true",''')

# S2 resume at most once per 30 s, never a duplicate of a queued message
edit("detect_demo.py", '''            if item is not None and item[0] == PRIO_STATUS and item[7] is None and priority > PRIO_STATUS:
                with self.cv:''',
     '''            resumed = getattr(self, "resumed_at", {})
            self.resumed_at = {k: v for k, v in resumed.items() if time.monotonic() - v < 30.0}
            if (item is not None and item[0] == PRIO_STATUS and item[7] is None and priority > PRIO_STATUS
                    and item[3] not in self.resumed_at and all(it[3] != item[3] for it in self.items)):
                self.resumed_at[item[3]] = time.monotonic()      # v9.1 S2: at most once per 30 s, no duplicates
                with self.cv:''')

# S3 log why the demo quits
edit("detect_demo.py", '''    signal.signal(signal.SIGINT, lambda *a: stop.update(flag=True))
    signal.signal(signal.SIGTERM, lambda *a: stop.update(flag=True))''',
     '''    signal.signal(signal.SIGINT, lambda *a: (print(f"{ts()} QUIT: SIGINT received", flush=True), stop.update(flag=True)))
    signal.signal(signal.SIGTERM, lambda *a: (print(f"{ts()} QUIT: SIGTERM received", flush=True), stop.update(flag=True)))''')
edit("detect_demo.py", '''        if key in (ord("q"), 27):
            break''',
     '''        if key in (ord("q"), 27):
            print(f"{ts()} QUIT: key {'q' if key == ord('q') else 'Esc'} pressed in the SafeStep window", flush=True)
            break''')

# ---------------------------------------------------------------- voice_cache.py: pre-render the new phrases
edit("voice_cache.py", '''    out = ["Obstacle ahead", "Possible step or stairs ahead"] + [f"Possible obstacle: {n}" for n in coco]''',
     '''    out = ["Obstacle ahead", "Possible step or stairs ahead"] + [f"Possible obstacle: {n}" for n in coco]
    # v9.1: location + pause wording (same rule as detect_demo.guidance_text)
    for subject in ["Obstacle", "Possible step or stairs"] + [f"Possible {n}" for n in coco]:
        out += [f"{subject} ahead. Please pause.", f"{subject} on your left. Please pause.",
                f"{subject} on your right. Please pause."]''')

# ---------------------------------------------------------------- hazard_layer.py
edit("hazard_layer.py", '''        self.appearance_fn, self.reid_sim, self.reid_s = None, 0.85, 30.0     # set appearance_fn to enable''',
     '''        self.appearance_fn, self.reid_sim, self.reid_s = None, 0.85, 30.0     # set appearance_fn to enable
        self.static_revive_s = 120.0      # v9.1 H1: unchanged warned region, camera still
        self.cover_s = 10.0               # v9.1 H2: just-warned region covers pieces inside it
        self.occluder_top, self.occluder_h = 0.06, 0.85     # v9.1 H3: near-lens piece (top of image, nearly full height)
        self.warned_regions = []          # (t, box, cum, z or None) of recent warnings, both layers''')
edit("hazard_layer.py", '''        self.dead = [dd for dd in self.dead if now - dd[1] <= max(self.revive_s, self.reid_s if self.appearance_fn else 0)]''',
     '''        self.dead = [dd for dd in self.dead if now - dd[1] <= max(self.revive_s, self.reid_s if self.appearance_fn else 0,
                                                                   self.static_revive_s if self.appearance_fn else 0)]''')
# H1 branch in the revival loop (before the appearance-after-move branch)
edit("hazard_layer.py", '''                if ok and mv <= self.revive_px and now - t_d <= self.revive_s:
                    if best is None or sc < best[0]:
                        best = (sc, dd)
                elif''',
     '''                if ok and mv <= self.revive_px and now - t_d <= self.revive_s:
                    if best is None or sc < best[0]:
                        best = (sc, dd)
                elif (ok and t.warned is not None and mv <= self.revive_px and now - t_d <= self.static_revive_s
                      and getattr(t, "hist", None) is not None
                      and (_iou(p["box"], t.box_now(cum)) >= 0.3
                           or _inter(p["box"], t.box_now(cum)) >= 0.6 * min(_area(p["box"]), _area(t.box_now(cum))))):
                    # v9.1 H1: the warned thing's OLD region still looks the same (nothing new put there) -> same thing
                    sim = self._sim(self._hist(t.box_now(cum)), t.hist)
                    if sim is not None and sim >= self.reid_sim and (best is None or 1.0 - sim < best[0]):
                        best = (1.0 - sim, dd)
                elif''')
# H2/H3 in the NEW loop, right before the duplicate check
edit("hazard_layer.py", '''            bx = t.box_now(cum)
            dup = [a for a in self.recent_alerts''',
     '''            bx = t.box_now(cum)
            if bx[1] <= self.occluder_top * self.H and (bx[3] - bx[1]) >= self.occluder_h * self.H:
                if not getattr(t, "occluder_logged", False):
                    t.occluder_logged = True
                    self._write({"kind": "not_floor_obstruction", "ptrack": t.id, "box": [int(v) for v in bx],
                                 "why": "reaches the top of the image and fills it (near the lens): left to camera "
                                        "health and the existing warnings"}, now)
                continue                          # v9.1 H3
            self.warned_regions = [w for w in self.warned_regions if now - w[0] <= self.cover_s]
            cov = None
            for w in self.warned_regions:
                wb = _shift(w[1], cum[0] - w[2][0], cum[1] - w[2][1])
                if _inter(bx, wb) >= 0.6 * _area(bx) and not (w[3] is not None and t.z_now() <= self.urgent_ratio * w[3]):
                    cov = w
                    break
            if cov is not None:                   # v9.1 H2
                t.warned = (now, t.z_now(), "covered by a region warned just before")
                self.n["covered_by_baseline"] += 1
                self._write({"kind": "covered_recent_region", "ptrack": t.id, "box": [int(v) for v in bx],
                             "why": "inside a region warned %.1f s ago, not nearer" % (now - cov[0])}, now)
                continue
            dup = [a for a in self.recent_alerts''')
# record warned regions: baseline alerts and this layer's own decisions
edit("hazard_layer.py", '''        if alert is not None:
            self.last_say = now                 # one speech gap across sources (no warning right on top of another)''',
     '''        if alert is not None:
            self.warned_regions.append((now, list(alert["box"]), tuple(cum), None))     # v9.1 H2
            self.last_say = now                 # one speech gap across sources (no warning right on top of another)''')
edit("hazard_layer.py", '''        self.decisions.append((now, kind, t.id, t.z_now(), d["box"], reason))''',
     '''        self.decisions.append((now, kind, t.id, t.z_now(), d["box"], reason))
        self.warned_regions.append((now, list(d["box"]), tuple(cum), t.z_now()))       # v9.1 H2''')
print("dev_v91 patched")

# ---------------------------------------------------------------- follow-up fixes (2026-11-15, after the old suites ran)
# The first H2 broke I3 / I12b (a NEW small object inside a just-warned region was silenced). H2 now covers only
# PARTS OF THE SAME THING: a region this layer warned (depth known), similar depth (within 25 %), camera still since.
edit("hazard_layer.py", '''                if _inter(bx, wb) >= 0.6 * _area(bx) and not (w[3] is not None and t.z_now() <= self.urgent_ratio * w[3]):''',
     '''                # only PARTS OF THE SAME THING: a region this layer warned, at a similar depth (within 25 %). A piece
                # inside a baseline region (depth unknown) or at another depth may be a new object: never covered.
                if (w[3] is not None and w[4] <= self.revive_px and _inter(bx, wb) >= 0.6 * _area(bx)
                        and abs(t.z_now() - w[3]) <= 0.25 * w[3]):''')
edit("hazard_layer.py", '''                dd[2] += moved''', '''                dd[2] += moved
            for w in self.warned_regions:           # v9.1 H2: camera motion since each recent warning
                w[4] += moved''')
edit("hazard_layer.py", '''self.warned_regions.append((now, list(alert["box"]), tuple(cum), None))''',
     '''self.warned_regions.append([now, list(alert["box"]), tuple(cum), None, 0.0])''')
edit("hazard_layer.py", '''self.warned_regions.append((now, list(d["box"]), tuple(cum), t.z_now()))''',
     '''self.warned_regions.append([now, list(d["box"]), tuple(cum), t.z_now(), 0.0])''')
# H1 keeps dead tracks 120 s; the appearance-after-a-camera-move revival must stay limited to reid_s (30 s)
edit("hazard_layer.py", '''                elif (self.appearance_fn is not None and t.warned is not None and getattr(t, "hist", None) is not None
                      and abs(p["z"] - t.z_med())''',
     '''                elif (self.appearance_fn is not None and t.warned is not None and getattr(t, "hist", None) is not None
                      and now - t_d <= self.reid_s           # v9.1: the dead list is now kept 120 s for H1 only
                      and abs(p["z"] - t.z_med())''')
print("dev_v91 follow-up fixes applied")

# H1 second fix (replay 11:12-11:16, 2026-11-15): H1 never fired because it required the foot-point gate, and the far
# door is proposed alternately as a 60 px strip and a 210 px region (base centre jumps about 70 px). H1 now needs:
# warned, camera still, <= 120 s, depth within gate_z, overlapping boxes, not a person track, and the OLD region
# still looking the same. The foot gate is not required (overlap + depth + appearance replace it).
edit("hazard_layer.py", '''                elif (ok and t.warned is not None and mv <= self.revive_px and now - t_d <= self.static_revive_s
                      and getattr(t, "hist", None) is not None''',
     '''                elif (t.warned is not None and mv <= self.revive_px and now - t_d <= self.static_revive_s
                      and getattr(t, "hist", None) is not None
                      and abs(p["z"] - t.z_med()) <= self.gate_z * max(1e-3, t.z_med())
                      and not (t.person_maps >= 2 and not on_person(p["box"]))''')
print("dev_v91 H1 second fix applied")

# H1 is OFF by default (2026-11-15 12:25): the replay of 11:12-11:16 showed NO benefit (11 decisions vs the RC's 10).
# Real cause of the far-end repeats: door / dressing table / wardrobe at similar depth are grouped differently every
# few seconds by the proposal step, so each grouping is a new obstruction. Not addressed in v9.1 (design decision
# needed). The rule stays in the code for the tests (which enable it explicitly) but never fires by default.
edit("hazard_layer.py", '''        self.static_revive_s = 120.0      # v9.1 H1: unchanged warned region, camera still''',
     '''        self.static_revive_s = 0.0        # v9.1 H1: OFF by default (no benefit shown on real footage); tests use 120''')
print("dev_v91 H1 switched off by default")

# B1 (owner 2026-11-15): stale Buddy replies must not play automatically after a warning. A warning now cancels every
# queued Buddy message: chat AND command replies (status priority with Buddy's own audio file). A Buddy message that
# arrives while a warning is playing or queued is dropped too. Nothing resumes by itself; "repeat" replays the last
# answer on request. SafeStep's own status messages (camera, sensors) are not Buddy's and are kept.
# [11:10:56: a queued second Buddy sentence played right after "Obstacle ahead"]
edit("detect_demo.py", '''        if not self.enabled or self.muted:
            return
        with self.cv:
            if priority >= PRIO_WARNING:''',
     '''        if not self.enabled or self.muted:
            return
        buddys = priority == PRIO_CHAT or (priority == PRIO_STATUS and audio_file is not None)
        if buddys and ((self.current_prio is not None and self.current_prio >= PRIO_WARNING)
                       or any(it[0] >= PRIO_WARNING for it in self.items)):
            self.log.append(("buddy_dropped", text))
            print(f"{ts()} Buddy message dropped (a warning is playing or queued): {text[:60]}", flush=True)
            return
        with self.cv:
            if priority >= PRIO_WARNING:''')
edit("detect_demo.py", '''                self.items = [it for it in self.items if it[0] != PRIO_CHAT]
                if len(self.items) < n0:
                    self.log.append(("chat_dropped", text))
                    print(f"{ts()} queued chat dropped ({n0 - len(self.items)}) because of a warning", flush=True)''',
     '''                self.items = [it for it in self.items
                              if not (it[0] == PRIO_CHAT or (it[0] == PRIO_STATUS and it[7] is not None))]
                if len(self.items) < n0:
                    self.log.append(("chat_dropped", text))
                    print(f"{ts()} queued Buddy messages dropped ({n0 - len(self.items)}) because of a warning", flush=True)''')
print("dev_v91 B1 applied")

# B2 (owner 2026-11-15 12:40: "i didnt want the lady voice ... buddies voice is only i need"): no espeak fallback
# while Buddy's voice (Piper cache) is available. A message without rendered audio:
#  - obstacle warning: plays the rendered generic "Obstacle ahead. Please pause." at once (a warning never waits);
#  - anything else: waits up to 6 s for Piper to render it (stepping aside for anything more important);
#  - still nothing: NOT spoken, logged. espeak is used only if Piper is entirely unavailable (wav_for is None).
edit("detect_demo.py", '''            with self.lock:
                cmd = (["paplay", audio_file] if audio_file and os.path.isfile(audio_file) and self.cmd_for("x")[0] == "spd-say"''',
     '''            if self.wav_for is not None and not (audio_file and os.path.isfile(audio_file)):
                fb, higher = None, False
                if priority >= PRIO_WARNING and protect_s:
                    fb = (self.wav_peek or self.wav_for)("Obstacle ahead. Please pause.")
                    if fb:
                        print(f"{ts()} no Buddy-voice audio for \\"{spoken}\\": generic obstacle phrase played instead", flush=True)
                deadline = time.monotonic() + 6.0
                while fb is None and time.monotonic() < deadline and self.running and not self.muted:
                    with self.cv:
                        higher = any(it[0] > priority for it in self.items)
                    if higher:
                        break
                    fb = (self.wav_peek or self.wav_for)(spoken)
                    if fb is None:
                        time.sleep(0.05)
                if higher:
                    with self.cv:
                        self.seq += 1
                        self.items.append((priority, time.monotonic(), self.seq, text, still_valid, protect_s,
                                           max(item_max_age or 0.0, 10.0), None))
                    self.log.append(("deferred", text))
                    continue
                if fb is None or not os.path.isfile(fb):
                    self.log.append(("no_buddy_audio", text))
                    print(f"{ts()} NOT SPOKEN (no Buddy-voice audio after 6 s; the old voice is disabled): {text}", flush=True)
                    continue
                audio_file = fb
            with self.lock:
                cmd = (["paplay", audio_file] if audio_file and os.path.isfile(audio_file) and self.cmd_for("x")[0] == "spd-say"''')
print("dev_v91 B2 applied")

# A1 ANNOUNCED-AREA MEMORY (owner decision 2026-11-15 12:50) for the far-background regrouping: door / dressing table /
# wardrobe at similar depth are grouped into different boxes every few seconds; each grouping looked new.
# A candidate is treated as already announced ONLY IF ALL of these hold (anything else is decided as before):
#   1 a current frame is available and the camera has not moved more than area_px (12 px, accumulated) since the
#     memory began: any larger movement ERASES the memory;
#   2 at least area_in (80 %) of the candidate's box was announced by THIS layer within area_s (120 s);
#   3 the candidate is not nearer than the nearest thing announced there by more than area_near (10 %);
#   4 the picture inside the WHOLE candidate box is unchanged, block by block (24 px blocks, brightness-normalised):
#     announced parts against the frame at their announcement, the rest against the frame when the memory began.
#     One changed block (something placed, moved, a person, a lighting change) -> not covered.
# A covered candidate is marked warned at its depth, so the normal "clearly nearer" URGENT rule still applies to it.
# References are kept in memory only (quarter-resolution grey values), never written to disk. Any error -> not covered.
# RESIDUAL RISK: a new object inside an announced area that changes no 24 px block by more than area_diff grey levels
# (same brightness as what was there) and is not >= 10 % nearer is not announced until the camera moves.
edit("hazard_layer.py", '''import json
import time
''', '''import json
import time

import numpy as np
''')
edit("hazard_layer.py", '''        self.warned_regions = []          # (t, box, cum, z or None) of recent warnings, both layers''',
     '''        self.warned_regions = []          # (t, box, cum, z or None) of recent warnings, both layers
        # v9.1 A1 announced-area memory (see make_v91.py)
        self.area_on, self.area_s, self.area_px, self.area_in = True, 120.0, 12.0, 0.80
        self.area_near, self.area_cell, self.area_diff = 0.10, 6, 22.0
        self.area = None                  # dict(ref, z, t, base, moved) on a quarter-resolution grid''')
edit("hazard_layer.py", '''            for w in self.warned_regions:           # v9.1 H2: camera motion since each recent warning
                w[4] += moved''', '''            for w in self.warned_regions:           # v9.1 H2: camera motion since each recent warning
                w[4] += moved
            if self.area is not None:               # v9.1 A1: camera movement erases the announced-area memory
                self.area["moved"] += moved
                if self.area["moved"] > self.area_px:
                    self.area = None
                    self._write({"kind": "announced_area_reset", "why": "camera moved"}, now)''')
edit("hazard_layer.py", '''    def _idw(self, d, now):''', '''    def _grey(self):
        f = getattr(self, "_frame", None)
        return None if f is None else f[::4, ::4].astype(np.float32).mean(axis=2)

    def _area_note(self, box, z, now):
        """Remember what was just announced (this layer's own decision): picture, depth and time inside its box."""
        try:
            g = self._grey()
            if g is None or not self.area_on:
                return
            if self.area is None or self.area["base"].shape != g.shape:
                self.area = {"ref": g.copy(), "z": np.full(g.shape, np.nan, np.float32),
                             "t": np.full(g.shape, -1e9, np.float64), "base": g.copy(), "moved": 0.0}
            x1, y1, x2, y2 = [int(v) // 4 for v in box]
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
            x1, y1, x2, y2 = [int(v) // 4 for v in box]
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
            d = g[y1:y2, x1:x2] - np.where(ann, a["ref"][y1:y2, x1:x2], a["base"][y1:y2, x1:x2])
            d -= np.median(d)                             # overall brightness change is not a change of content
            hh, ww = (d.shape[0] // c) * c, (d.shape[1] // c) * c
            blocks = np.abs(d[:hh, :ww].reshape(hh // c, c, ww // c, c).mean(axis=(1, 3)))
            if float(blocks.max()) > self.area_diff:
                return None                               # something in the box looks different: decide normally
            return ("unchanged part of an area announced %.0f-%.0f s ago, not nearer (%.2f vs %.2f); largest block "
                    "change %.0f" % (now - float(a["t"][y1:y2, x1:x2][ann].max()),
                                     now - float(a["t"][y1:y2, x1:x2][ann].min()), z, z_near, float(blocks.max())))
        except Exception:  # noqa: BLE001 - on any doubt: not covered
            return None

    def _idw(self, d, now):''')
# use it: in the NEW loop right after the H3 check (before H2 / duplicates)
edit("hazard_layer.py", '''            self.warned_regions = [w for w in self.warned_regions if now - w[0] <= self.cover_s]
            cov = None''', '''            why_area = self._area_covered(bx, t.z_now(), now)
            if why_area is not None:              # v9.1 A1
                t.warned = (now, t.z_now(), "announced area")
                self.n["covered_by_baseline"] += 1
                self._write({"kind": "covered_announced_area", "ptrack": t.id, "box": [int(v) for v in bx],
                             "z": round(t.z_now(), 3), "why": why_area}, now)
                continue
            self.warned_regions = [w for w in self.warned_regions if now - w[0] <= self.cover_s]
            cov = None''')
edit("hazard_layer.py", '''        self.warned_regions.append([now, list(d["box"]), tuple(cum), t.z_now(), 0.0])''',
     '''        self.warned_regions.append([now, list(d["box"]), tuple(cum), t.z_now(), 0.0])
        self._area_note(d["box"], t.z_now(), now)                                        # v9.1 A1''')
print("dev_v91 A1 announced-area memory applied")
