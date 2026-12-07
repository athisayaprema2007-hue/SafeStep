#!/usr/bin/env python3
"""Build dev_v92 from the dev_v91 copy in ~/safestep/dev_v92: fixes for the independent audit of 2026-11-15.
Every edit asserts its anchor exists exactly once. No detection threshold is changed. New-layer speech stays opt-in.

F1 identity     the association gate used only the horizontal foot distance; it now uses the foot POINT (x and y).
F2 area memory  (stays OFF by default) unchanged-picture check: mean of ABSOLUTE differences per block and per colour
                channel at half resolution (was: signed mean of quarter-resolution grey, where lighter and darker
                cancel); camera movement: the memory is erased by the camera's net EXCURSION as well as by summed
                movement (movements under 2 px per frame were never counted). Same excursion test for the H2 rule.
F3 mute         the supervisor's FAILED-mode announcement obeys mute; the mute state is read from the demo's last
                heartbeat even when the demo has already exited (a mute just before a crash was lost).
F4 privacy      --snapshots defaults to empty (no image saved unless asked) in the demo; the supervisor gets an
                explicit, default-off --snapshots option; the start-up log states the image-saving state.
F5 delivery     a decision is not a delivered warning. With new-layer speech on, the layer waits for the speech
                queue's report: dropped / cut early -> the hazard is NOT left 'warned' and is decided again while it
                is present; decided while muted -> marked unspoken, and hazards still present at unmute are evaluated
                afresh (no backlog). Shadow mode (speech off) is unchanged.
F6 urgency      URGENT hazard decisions use PRIO_URGENT (with the pre-rendered "Warning," lead-in phrases).
F7 tests        see fix_tests() below: one build root, provenance, failing exit status."""
import os
import re

D = os.path.expanduser("~/safestep/dev_v92")
SRC = os.path.expanduser("~/safestep/dev_v91")

# Rebuildable: always start from dev_v91's files (read only), so a half-applied run can simply be repeated.
import shutil  # noqa: E402

for _f in ("detect_demo.py", "hazard_layer.py", "supervisor.py", "voice_cache.py"):
    shutil.copyfile(os.path.join(SRC, _f), os.path.join(D, _f))
for _f in sorted(os.listdir(os.path.join(SRC, "tests"))):
    if _f.startswith("test_") and _f.endswith(".py"):
        shutil.copyfile(os.path.join(SRC, "tests", _f), os.path.join(D, "tests", _f))


def edit(path, old, new, count=1):
    p = os.path.join(D, path)
    s = open(p).read()
    n = s.count(old)
    assert n == count, f"{path}: anchor found {n} times, expected {count}:\n{old[:160]}"
    open(p, "w").write(s.replace(old, new))


# =================================================================== detect_demo.py
edit("detect_demo.py", 'VERSION_LABEL = ("SafeStep v9.1 DEV (Buddy single voice; location + pause wording; v9.0 RC hazard layer + H1-H3; new-layer speech OFF unless --hazard-speak) - NOT VALIDATED: "',
     'VERSION_LABEL = ("SafeStep v9.2 DEV (v9.1 + audit fixes F1-F7; announced-area suppression OFF; new-layer speech OFF unless --hazard-speak) - NOT VALIDATED: "')

# F6
edit("detect_demo.py", '''def guidance_text(base, where):''', '''def hazard_priority(kind):
    """v9.2 F6: an URGENT hazard decision is spoken at the urgent priority (it interrupts an ordinary warning)."""
    return PRIO_URGENT if kind == "urgent" else PRIO_WARNING


def guidance_text(base, where):''')

# F4
edit("detect_demo.py", '''    ap.add_argument("--snapshots", default="/home/athisayacherub/safestep/snapshots",
                    help="folder for alert snapshots and latest.jpg ('' to disable)")''',
     '''    ap.add_argument("--snapshots", default="",
                    help="v9.2: OFF by default. Folder for alert snapshots and latest.jpg; images are saved only "
                         "when a folder is given")''')
edit("detect_demo.py", '''    print(f"{ts()} VERSION {VERSION_LABEL}", flush=True)''',
     '''    print(f"{ts()} VERSION {VERSION_LABEL}", flush=True)
    print(f"{ts()} image saving: snapshots {'ON -> ' + args.snapshots if args.snapshots else 'OFF'}; "
          f"frame recording {'ON' if args.record else 'OFF'}", flush=True)''')

# F5 speech queue: report what happened to a message
edit("detect_demo.py", '''        self.seq = 0
''', '''        self.seq = 0
        self.results = {}                            # v9.2 F5: seq -> callback(status) for delivery reports
''')
edit("detect_demo.py", '''    def say(self, text, still_valid=lambda: True, priority=PRIO_WARNING, protect_s=0.0, max_age=None,
            audio_file=None):''', '''    def say(self, text, still_valid=lambda: True, priority=PRIO_WARNING, protect_s=0.0, max_age=None,
            audio_file=None, on_result=None):''')
edit("detect_demo.py", '''        if not self.enabled or self.muted:
            return
        buddys =''', '''        if not self.enabled or self.muted:
            self._notify(on_result, "dropped:" + ("muted" if self.muted else "disabled"))    # v9.2 F5
            return
        buddys =''')
edit("detect_demo.py", '''                               audio_file if priority <= PRIO_STATUS else None))   # pre-rendered audio: buddy only
            if len(self.items) > self.capacity:     # drop the lowest-priority, then oldest, message
                victim = min(self.items, key=lambda it: (it[0], it[2]))
                self.items.remove(victim)
                self.dropped_full += 1''', '''                               audio_file if priority <= PRIO_STATUS else None))   # pre-rendered audio: buddy only
            if on_result is not None:
                self.results[self.seq] = on_result
            if len(self.items) > self.capacity:     # drop the lowest-priority, then oldest, message
                victim = min(self.items, key=lambda it: (it[0], it[2]))
                self.items.remove(victim)
                self.dropped_full += 1
                self._result(victim[2], "dropped:overflow")''')
edit("detect_demo.py", '''    def build_cmd(self, text, priority):''', '''    # v9.2 F5: delivery reports. status: "dropped:<why>" (never played), "started", "completed",
    # "cut:<seconds played>". The callback runs on the speech thread: it must only hand the status over.
    @staticmethod
    def _notify(cb, status):
        if cb is not None:
            try:
                cb(status)
            except Exception as e:  # noqa: BLE001 - a report must never break the voice
                print(f"{ts()} speech result callback failed: {e}", flush=True)

    def _result(self, seq_id, status, final=True):
        cb = self.results.pop(seq_id, None) if final else self.results.get(seq_id)
        self._notify(cb, status)

    def build_cmd(self, text, priority):''')
edit("detect_demo.py", '''    def _clear(self):
        with self.cv:
            self.items.clear()''', '''    def _clear(self):
        with self.cv:
            gone = [it[2] for it in self.items]
            self.items.clear()
        for seq_id in gone:
            self._result(seq_id, "dropped:cleared")''')
edit("detect_demo.py", '''            priority, t_enq, _, text, still_valid, protect_s, item_max_age, audio_file = item
            age = time.monotonic() - t_enq
            if self.muted:
                continue''', '''            priority, t_enq, seq_id, text, still_valid, protect_s, item_max_age, audio_file = item
            age = time.monotonic() - t_enq
            if self.muted:
                self._result(seq_id, "dropped:muted")
                continue''')
edit("detect_demo.py", '''                print(f"{ts()} speech dropped (stale {age:.2f}s): {text}", flush=True)
                continue''', '''                print(f"{ts()} speech dropped (stale {age:.2f}s): {text}", flush=True)
                self._result(seq_id, "dropped:stale")
                continue''')
edit("detect_demo.py", '''                print(f"{ts()} speech dropped (no longer valid before speaking): {text}", flush=True)
                continue''', '''                print(f"{ts()} speech dropped (no longer valid before speaking): {text}", flush=True)
                self._result(seq_id, "dropped:invalid")
                continue''')
edit("detect_demo.py", '''                            self.seq += 1
                            self.items.append((priority, time.monotonic(), self.seq, text, still_valid, protect_s,''',
     '''                            self.seq += 1
                            if seq_id in self.results:              # the report follows the re-queued message
                                self.results[self.seq] = self.results.pop(seq_id)
                            self.items.append((priority, time.monotonic(), self.seq, text, still_valid, protect_s,''')
edit("detect_demo.py", '''                        self.seq += 1
                        self.items.append((priority, time.monotonic(), self.seq, text, still_valid, protect_s,''',
     '''                        self.seq += 1
                        if seq_id in self.results:                  # the report follows the re-queued message
                            self.results[self.seq] = self.results.pop(seq_id)
                        self.items.append((priority, time.monotonic(), self.seq, text, still_valid, protect_s,''')
edit("detect_demo.py", '''                    self.log.append(("no_buddy_audio", text))''', '''                    self.log.append(("no_buddy_audio", text))
                    self._result(seq_id, "dropped:no_audio")''')
edit("detect_demo.py", '''            self.log.append(("say", text))
            self.last_text = text''', '''            self.log.append(("say", text))
            self._result(seq_id, "started", final=False)
            self.last_text = text''')
edit("detect_demo.py", '''            self.current_prio = None
            write_json_atomic(self.speaking_file, {"speaking": False, "t_mono": time.monotonic(), "prio": priority})''',
     '''            rc = self.proc.poll()
            self._result(seq_id, "completed" if rc == 0 else f"cut:{time.monotonic() - t_start:.2f}")
            self.current_prio = None
            write_json_atomic(self.speaking_file, {"speaking": False, "t_mono": time.monotonic(), "prio": priority})''')

# F5 + F6 at the hazard-layer call site
edit("detect_demo.py", '''            if hz is not None:                     # v8.0: shadow hazard decisions (never spoken)''',
     '''            if hz is not None:                     # v8.0: shadow hazard decisions (never spoken)
                hz.set_speech(args.hazard_speak, speaker.enabled and not speaker.muted, mono)      # v9.2 F5''')
edit("detect_demo.py", '''                                    still_valid=lambda pid=hd["ptrack"]: hz.track_active(pid, time.monotonic()),
                                    priority=PRIO_WARNING, protect_s=OBSTACLE_PROTECT_S)''',
     '''                                    still_valid=lambda pid=hd["ptrack"]: hz.track_active(pid, time.monotonic()),
                                    priority=hazard_priority(hd["kind"]), protect_s=OBSTACLE_PROTECT_S,
                                    on_result=lambda st, pid=hd["ptrack"]: hz.ack(pid, st))       # v9.2 F5, F6''')

# =================================================================== voice_cache.py (F6: urgent lead-in phrases)
edit("voice_cache.py", '''    for subject in ["Obstacle", "Possible step or stairs"] + [f"Possible {n}" for n in coco]:''',
     '''    if lead_in:                                  # v9.2 F6: URGENT hazard decisions (never named) with the lead-in
        out += [f"{lead_in} Obstacle ahead. Please pause.", f"{lead_in} Obstacle on your left. Please pause.",
                f"{lead_in} Obstacle on your right. Please pause."]
    for subject in ["Obstacle", "Possible step or stairs"] + [f"Possible {n}" for n in coco]:''')

# =================================================================== supervisor.py (F3, F4)
edit("supervisor.py", '''        if hb and demo.alive() and hb.get("pid") == demo.proc.pid and hb.get("voice") in ("on", "muted"):
            voice = hb["voice"]''', '''        # v9.2 F3: the demo's LAST heartbeat counts even if it has already exited (a mute just before a crash was
        # lost, and the restarted demo came back with the voice on)
        if (hb and demo.proc is not None and hb.get("pid") == demo.proc.pid
                and hb.get("voice") in ("on", "muted")):
            voice = hb["voice"]''')
edit("supervisor.py", '''            speak("SafeStep has stopped working. Do not rely on it.", a)''',
     '''            if voice == "on":
                speak("SafeStep has stopped working. Do not rely on it.", a)
            else:                                    # v9.2 F3: muted means silent, on every speech path
                log("(muted: NOT said) SafeStep has stopped working. Do not rely on it.")''')
edit("supervisor.py", '''    ap.add_argument("--hazard-speak", action="store_true",''',
     '''    ap.add_argument("--snapshots", default="",
                    help="v9.2 F4: folder for alert snapshots; images are saved ONLY when this is given")
    ap.add_argument("--hazard-speak", action="store_true",''')
edit("supervisor.py", '''                + (["--record", "--decision-log"] if a.check_log else []))''',
     '''                + (["--record", "--decision-log"] if a.check_log else [])
                + (["--snapshots", a.snapshots] if a.snapshots else []))''')

# =================================================================== hazard_layer.py
edit("hazard_layer.py", '''import json
import time
''', '''import collections
import json
import time
''')
# F1
edit("hazard_layer.py", '''        du = abs(fp[0] - ft[0])''',
     '''        # v9.2 F1: the foot POINT, as documented. Only the horizontal distance was used, so two objects at the same
        # x and depth but far apart vertically were one identity (and the second inherited the first one's warning).
        du = ((fp[0] - ft[0]) ** 2 + (fp[1] - ft[1]) ** 2) ** 0.5''')
# F2: off by default
edit("hazard_layer.py", '''        self.area_on, self.area_s, self.area_px, self.area_in = True, 120.0, 12.0, 0.80
        self.area_near, self.area_cell, self.area_diff = 0.10, 6, 22.0''',
     '''        self.area_on, self.area_s, self.area_px, self.area_in = False, 120.0, 12.0, 0.80   # v9.2: OFF by default
        self.area_near, self.area_cell, self.area_diff = 0.10, 12, 22.0    # 12 half-resolution samples = 24 px blocks
        # v9.2 F5 delivery acknowledgment
        self.require_ack, self.speech_ok = False, True
        self.acks = collections.deque()   # (ptrack id, status) from the speech thread
        self.pending = {}                 # ptrack id -> what to restore if the warning is not delivered
        self.deliver_min_s = 1.0          # a warning cut off earlier than this was not heard''')
# F2: excursion-based reset (memory + H2 regions)
edit("hazard_layer.py", '''            if self.area is not None:               # v9.1 A1: camera movement erases the announced-area memory
                self.area["moved"] += moved
                if self.area["moved"] > self.area_px:
                    self.area = None
                    self._write({"kind": "announced_area_reset", "why": "camera moved"}, now)''',
     '''            if self.area is not None:               # v9.1 A1: summed movement (frames moving more than 2 px)
                self.area["moved"] += moved
        # v9.2 F2: also the camera's net EXCURSION since the memory / the warning. Movements under 2 px per frame
        # were never counted above, so a slow drift never reached the limit.
        for w in self.warned_regions:
            w[5][0], w[5][1] = min(w[5][0], cum[0]), max(w[5][1], cum[0])
            w[5][2], w[5][3] = min(w[5][2], cum[1]), max(w[5][3], cum[1])
        if self.area is not None:
            e = self.area["exc"]
            e[0], e[1], e[2], e[3] = min(e[0], cum[0]), max(e[1], cum[0]), min(e[2], cum[1]), max(e[3], cum[1])
            if self.area["moved"] > self.area_px or max(e[1] - e[0], e[3] - e[2]) > self.area_px:
                self.area = None
                self._write({"kind": "announced_area_reset", "why": "camera moved"}, now)''')
edit("hazard_layer.py", '''                if (w[3] is not None and w[4] <= self.revive_px and _inter(bx, wb) >= 0.6 * _area(bx)''',
     '''                if (w[3] is not None and w[4] <= self.revive_px
                        and max(w[5][1] - w[5][0], w[5][3] - w[5][2]) <= self.revive_px
                        and _inter(bx, wb) >= 0.6 * _area(bx)''')
edit("hazard_layer.py", '''            self.warned_regions.append([now, list(alert["box"]), tuple(cum), None, 0.0])     # v9.1 H2''',
     '''            self.warned_regions.append([now, list(alert["box"]), tuple(cum), None, 0.0,
                                        [cum[0], cum[0], cum[1], cum[1]]])                # v9.1 H2''')
# F2: image-change measure
edit("hazard_layer.py", '''    def _grey(self):
        f = getattr(self, "_frame", None)
        return None if f is None else f[::4, ::4].astype(np.float32).mean(axis=2)''',
     '''    def _grey(self):
        """v9.2 F2: half-resolution samples, all three colour channels (was: quarter-resolution grey)."""
        f = getattr(self, "_frame", None)
        return None if f is None else f[::2, ::2].astype(np.float32)''')
edit("hazard_layer.py", '''                self.area = {"ref": g.copy(), "z": np.full(g.shape, np.nan, np.float32),
                             "t": np.full(g.shape, -1e9, np.float64), "base": g.copy(), "moved": 0.0}
            x1, y1, x2, y2 = [int(v) // 4 for v in box]''',
     '''                c0 = getattr(self, "_cum", (0.0, 0.0))
                self.area = {"ref": g.copy(), "z": np.full(g.shape[:2], np.nan, np.float32),
                             "t": np.full(g.shape[:2], -1e9, np.float64), "base": g.copy(), "moved": 0.0,
                             "exc": [c0[0], c0[0], c0[1], c0[1]]}
            x1, y1, x2, y2 = [int(v) // 2 for v in box]''')
edit("hazard_layer.py", '''            x1, y1, x2, y2 = [int(v) // 4 for v in box]
            x1, y1, x2, y2 = max(0, x1), max(0, y1), min(g.shape[1], x2), min(g.shape[0], y2)''',
     '''            x1, y1, x2, y2 = [int(v) // 2 for v in box]
            x1, y1, x2, y2 = max(0, x1), max(0, y1), min(g.shape[1], x2), min(g.shape[0], y2)''')
edit("hazard_layer.py", '''            d = g[y1:y2, x1:x2] - np.where(ann, a["ref"][y1:y2, x1:x2], a["base"][y1:y2, x1:x2])
            d -= np.median(d)                             # overall brightness change is not a change of content
            hh, ww = (d.shape[0] // c) * c, (d.shape[1] // c) * c
            blocks = np.abs(d[:hh, :ww].reshape(hh // c, c, ww // c, c).mean(axis=(1, 3)))''',
     '''            d = g[y1:y2, x1:x2] - np.where(ann[..., None], a["ref"][y1:y2, x1:x2], a["base"][y1:y2, x1:x2])
            d -= np.median(d, axis=(0, 1))                # an overall change of brightness / colour cast is not content
            hh, ww = (d.shape[0] // c) * c, (d.shape[1] // c) * c
            # v9.2 F2: mean of the ABSOLUTE differences per block and per channel. The signed mean let lighter and
            # darker pixels inside a block cancel (every pixel changed by 80 -> "largest block change 0").
            blocks = np.abs(d[:hh, :ww]).reshape(hh // c, c, ww // c, c, 3).mean(axis=(1, 3)).max(axis=-1)''')
edit("hazard_layer.py", '''        self._frame = frame
        self._persons =''', '''        self._frame = frame
        self._cum = tuple(cum)
        self._persons =''')

# F5: layer side
edit("hazard_layer.py", '''        self.n["frames"] += 1
''', '''        self.n["frames"] += 1
        self._take_acks(now)                                                              # v9.2 F5
''')
edit("hazard_layer.py", '''            if t.warned is not None or t.person_maps >= 1:
                continue
            link_pending =''', '''            if t.warned is not None or t.person_maps >= 1:
                continue
            if getattr(t, "retry_after", 0.0) > now:      # v9.2 F5: several undelivered attempts -> back off
                continue
            link_pending =''')
edit("hazard_layer.py", '''    def _say(self, kind, t, cum, now, reason):
        t.warned = (now, t.z_now(), kind)''', '''    # ---- v9.2 F5: a decision is not a delivered warning ----------------------------------------------------
    def set_speech(self, require_ack, speech_ok, now):
        """Main loop, every frame: require_ack = new-layer speech is on; speech_ok = the voice can speak now.
        When the voice comes back, hazards decided while it was off and STILL present are evaluated afresh."""
        back = bool(require_ack) and bool(speech_ok) and not self.speech_ok
        self.require_ack, self.speech_ok = bool(require_ack), bool(speech_ok)
        if back:
            n = 0
            for t in self.tracks:
                if t.warned is not None and str(t.warned[2]).startswith("unspoken"):
                    b = getattr(t, "warned_before", None)
                    t.warned = None if (b is None or str(b[2]).startswith("unspoken")) else b
                    n += 1
            self._write({"kind": "reevaluate_after_unmute", "tracks": n}, now)

    def ack(self, ptrack, status):
        """Speech thread: only hand the report over; it is applied on the main thread in the next update."""
        self.acks.append((ptrack, str(status)))

    def _take_acks(self, now):
        while self.acks:
            pid, status = self.acks.popleft()
            pend = self.pending.get(pid)
            if pend is None:
                continue
            if status == "started":
                pend["started"] = now
                self._write({"kind": "delivery", "ptrack": pid, "status": status}, now)
                continue
            played = float(status.split(":")[1]) if status.startswith("cut:") else None
            delivered = status == "completed" or (played is not None and played >= self.deliver_min_s)
            self.pending.pop(pid, None)
            if delivered:
                self.n["delivered"] = self.n.get("delivered", 0) + 1
                self._area_note(pend["box"], pend["z"], now)
                self._write({"kind": "delivery", "ptrack": pid, "status": status, "result": "delivered"}, now)
                continue
            t = next((x for x in self.tracks if x.id == pid), None) or \\
                next((dd[0] for dd in self.dead if dd[0].id == pid), None)
            if t is not None:
                t.warned = pend["before"]                   # not heard: the hazard is NOT warned
                t.undelivered = getattr(t, "undelivered", 0) + 1
                t.retry_after = now + (10.0 if t.undelivered >= 3 else 0.0)
            if pend["region"] in self.warned_regions:
                self.warned_regions.remove(pend["region"])
            self.n["undelivered"] = self.n.get("undelivered", 0) + 1
            self._write({"kind": "delivery", "ptrack": pid, "status": status,
                         "result": "NOT delivered: warned state restored, the hazard will be decided again"}, now)

    def _say(self, kind, t, cum, now, reason):
        before = t.warned
        t.warned_before = before
        t.warned = (now, t.z_now(), kind)''')
edit("hazard_layer.py", '''        self.decisions.append((now, kind, t.id, t.z_now(), d["box"], reason))
        self.warned_regions.append([now, list(d["box"]), tuple(cum), t.z_now(), 0.0])
        self._area_note(d["box"], t.z_now(), now)                                        # v9.1 A1       # v9.1 H2''',
     '''        self.decisions.append((now, kind, t.id, t.z_now(), d["box"], reason))
        region = [now, list(d["box"]), tuple(cum), t.z_now(), 0.0, [cum[0], cum[0], cum[1], cum[1]]]
        if self.require_ack and not self.speech_ok:
            # the voice is off: nothing is heard. Logged, marked unspoken; not a warned region.
            t.warned = (now, t.z_now(), "unspoken:" + kind)
            d["delivery"] = "unspoken (voice muted or off)"
        elif self.require_ack:
            self.warned_regions.append(region)                                           # v9.1 H2
            self.pending[t.id] = {"before": before, "t": now, "region": region, "box": list(d["box"]),
                                  "z": t.z_now()}
            d["delivery"] = "pending"
        else:                                             # shadow mode: bookkeeping only, as before
            self.warned_regions.append(region)                                           # v9.1 H2
            self._area_note(d["box"], t.z_now(), now)                                    # v9.1 A1
            d["delivery"] = "shadow"''')
print("dev_v92: source fixes applied")


# =================================================================== tests (F7)
def fix_tests():
    T = os.path.join(D, "tests")
    HIST = {"test_v76.py", "test_ports.py", "test_regress_v80.py"}   # compare / document OLD versions on purpose
    changed = []
    for fn in sorted(os.listdir(T)):
        if not (fn.startswith("test_") and fn.endswith(".py")) or fn in HIST or fn == "test_audit_v92.py":
            continue
        p = os.path.join(T, fn)
        s0 = s = open(p).read()
        # one build root: every hard-coded build path becomes the build under test
        s = s.replace('"/home/athisayacherub/safestep/dev_v76/esp32"', '_buildroot.use("esp32") and os.path.join(_buildroot.ROOT, "esp32")')
        s = s.replace('"/home/athisayacherub/safestep/dev_v76"', "_buildroot.ROOT")
        s = s.replace('os.path.expanduser("~/safestep/dev_v76")', "_buildroot.ROOT")
        if "_buildroot" in s and "import _buildroot" not in s:
            m = re.search(r"^(import |from )", s, re.M)
            s = s[:m.start()] + "import os  # noqa: F811\nimport _buildroot  # v9.2 F7: the build under test\n" + s[m.start():]
        # failing exit status + provenance at the end
        if "sys.exit(" not in s and "_buildroot.finish(" not in s:
            if "import _buildroot" not in s:
                m = re.search(r"^(import |from )", s, re.M)
                s = s[:m.start()] + "import _buildroot  # v9.2 F7: provenance + exit status\n" + s[m.start():]
            tail = s.rstrip("\n").split("\n")[-1]
            if "KNOWN GAP" in tail and fn == "test_regress_v82.py":
                s = s.rstrip("\n") + '''
# v9.2 F7: only the two DOCUMENTED gaps may fail; any other failing case is a failure of this run
_known = ("P2b", "N2")
_unexpected = [n for n, ok in results if not ok and not n.startswith(_known)]
for _n in _unexpected:
    print("UNEXPECTED FAILURE (not a documented gap):", _n)
_buildroot.finish(len(_unexpected), f"{len(results) - n_gap} pass, {n_gap} known gap(s), {len(_unexpected)} unexpected")
'''
            elif fn == "test_filter.py":
                s = s.rstrip("\n") + "\n_buildroot.finish(sum(1 for _, c in results if not c))\n"
            elif fn == "test_identity_v82.py":
                s = s.rstrip("\n") + "\n_buildroot.finish(res.count(False))\n"
            else:
                s = s.rstrip("\n") + "\n_buildroot.finish(fails)\n"
        if s != s0:
            open(p, "w").write(s)
            changed.append(fn)
    return changed


print("dev_v92: tests rerouted / given exit status:", ", ".join(fix_tests()))


# ---- F1, second part (found by case F1a after the gate fix): the "part of a live track" and "merged view" rules
# also looked only at x. A piece is part of a track / a merged view of it only if they also share height: the
# vertical centre of one lies inside the vertical extent of the other. No new threshold.
edit("hazard_layer.py", '''    @staticmethod
    def _foot(box):''', '''    @staticmethod
    def _vshare(a, b):
        """True if box a's vertical centre lies inside box b's vertical extent, or b's inside a's."""
        ca, cb = 0.5 * (a[1] + a[3]), 0.5 * (b[1] + b[3])
        return b[1] <= ca <= b[3] or a[1] <= cb <= a[3]

    @staticmethod
    def _foot(box):''')
edit("hazard_layer.py", '''            part = [t for t in self.tracks if t.box_now(cum)[0] <= fp[0] <= t.box_now(cum)[2]
                    and abs(p["z"] - t.z_now())''', '''            part = [t for t in self.tracks if t.box_now(cum)[0] <= fp[0] <= t.box_now(cum)[2]
                    and self._vshare(p["box"], t.box_now(cum))                            # v9.2 F1
                    and abs(p["z"] - t.z_now())''')
edit("hazard_layer.py", '''            spans = [t for t in self.tracks if p["box"][0] <= self._foot(t.box_now(cum))[0] <= p["box"][2]
                     and abs(p["z"] - t.z_now())''', '''            spans = [t for t in self.tracks if p["box"][0] <= self._foot(t.box_now(cum))[0] <= p["box"][2]
                     and self._vshare(p["box"], t.box_now(cum))                           # v9.2 F1
                     and abs(p["z"] - t.z_now())''')
print("dev_v92: F1 part-of / merged-view height test applied")


# ====================================================================================================================
# PART 2 (owner instructions of 2026-11-15 14:30). No detection threshold is changed. Area suppression stays OFF.
# V1 voice      Buddy's voice normally. A WARNING (obstacle, system failure) without a voice file is spoken AT ONCE:
#               first a Buddy-voice substitute if one exists, otherwise the OLD voice (logged "FALLBACK"). It is never
#               discarded and never waits. Status messages still wait for Buddy's voice and are not said in the old one.
# D1 delivery   the EXISTING warnings also wait for the speech queue's report: not delivered -> the alert is undone
#               (track not 'alerted', place memory removed) and the object is alerted again while it is present;
#               alerted while the voice was off -> re-evaluated at unmute only if still in the path.
# S1 drift      identity revival also counts the camera's net excursion since the track died (slow drift under 2 px
#               per frame was never counted).
# P1 pairing    depth map and floor labels must come from the same moment: the floor labels nearest in capture time
#               are used; if they are more than 0.15 s apart or the camera moved more than 8 px between them, that
#               depth map is NOT used for proposals (counted and logged).
# L1 latency    hazard processing is timed separately ("hazard" = the layer's own time, "read2hazard" = frame read to
#               the end of hazard decisions). "read2decision" remains the EXISTING filter's figure only.
# T1 tests      test_v75 gets a failing exit status; outdated expectations updated only where the owner's instructions
#               establish the behaviour (noted at each change).

# ---------------------------------------------------------------- V1
edit("detect_demo.py", '''                if (audio_file is None and self.wav_wait_s > 0 and not protect_s and priority <= PRIO_WARNING):''',
     '''                if (audio_file is None and self.wav_wait_s > 0 and not protect_s and priority < PRIO_WARNING):   # v9.2 V1: warnings never wait''')
edit("detect_demo.py", '''            if self.wav_for is not None and not (audio_file and os.path.isfile(audio_file)):
                fb, higher = None, False
                if priority >= PRIO_WARNING and protect_s:
                    fb = (self.wav_peek or self.wav_for)("Obstacle ahead. Please pause.")
                    if fb:
                        print(f"{ts()} no Buddy-voice audio for \\"{spoken}\\": generic obstacle phrase played instead", flush=True)
                deadline = time.monotonic() + 6.0
                while fb is None and time.monotonic() < deadline and self.running and not self.muted:''',
     '''            old_voice = False
            if self.wav_for is not None and not (audio_file and os.path.isfile(audio_file)):
                fb, higher = None, False
                if priority >= PRIO_WARNING:
                    # v9.2 V1: a warning is never discarded and never waits for want of a voice file
                    for cand in ([text] if spoken != text else []) + (["Obstacle ahead. Please pause."] if protect_s else []):
                        fb = (self.wav_peek or self.wav_for)(cand)
                        if fb:
                            print(f"{ts()} no Buddy-voice audio for \\"{spoken}\\": Buddy-voice substitute \\"{cand}\\" played", flush=True)
                            break
                    if fb is None:
                        old_voice = True
                        self.old_voice_used = getattr(self, "old_voice_used", 0) + 1
                        self.log.append(("old_voice", text))
                        print(f"{ts()} FALLBACK: no Buddy-voice audio for \\"{spoken}\\" - spoken at once in the OLD voice "
                              f"(emergency fallback #{self.old_voice_used})", flush=True)
                deadline = time.monotonic() + 6.0
                while fb is None and not old_voice and time.monotonic() < deadline and self.running and not self.muted:''')
edit("detect_demo.py", '''                if fb is None or not os.path.isfile(fb):
                    self.log.append(("no_buddy_audio", text))''', '''                if not old_voice and (fb is None or not os.path.isfile(fb)):
                    self.log.append(("no_buddy_audio", text))''')
edit("detect_demo.py", '''                audio_file = fb
            with self.lock:''', '''                audio_file = None if old_voice else fb
            with self.lock:''')

# ---------------------------------------------------------------- P1 + helper
edit("detect_demo.py", '''def hazard_priority(kind):''', '''class LabHistory:
    """v9.2 P1: recent floor-label maps with their capture time and camera position, so a depth map is paired with
    the labels of the SAME moment (it arrives 0.2-0.5 s after its frame; the newest labels describe a later frame)."""

    def __init__(self, keep_s=2.0, max_dt=0.15, max_px=8.0):
        self.keep_s, self.max_dt, self.max_px = keep_s, max_dt, max_px
        self.items = collections.deque()
        self.matched = self.rejected = 0

    def add(self, t_cap, shift, lab):
        self.items.append((t_cap, (float(shift[0]), float(shift[1])), lab.copy()))
        while self.items and t_cap - self.items[0][0] > self.keep_s:
            self.items.popleft()

    def match(self, t_cap, shift):
        """-> (labels, reason). labels is None when no stored map is from the same moment."""
        if not self.items:
            self.rejected += 1
            return None, "no floor labels stored"
        t, s, lab = min(self.items, key=lambda it: abs(it[0] - t_cap))
        dt, moved = abs(t - t_cap), max(abs(s[0] - shift[0]), abs(s[1] - shift[1]))
        if dt > self.max_dt or moved > self.max_px:
            self.rejected += 1
            return None, f"nearest floor labels are {dt:.2f} s away, camera moved {moved:.0f} px between them"
        self.matched += 1
        return lab, f"floor labels {dt * 1000:.0f} ms from the depth frame, camera moved {moved:.0f} px"


def hazard_priority(kind):''')
edit("detect_demo.py", '''    fmask_seq, fmask = -1, None
''', '''    fmask_seq, fmask = -1, None
    lab_hist, pair_lab, pair_why = LabHistory(), None, ""          # v9.2 P1
    alert_acks, voice_was_ok = collections.deque(), True           # v9.2 D1
''')
edit("detect_demo.py", '''            lab, ran = fs.update(frame)
            if ran:''', '''            lab, ran = fs.update(frame)
            if ran:
                lab_hist.add(t_cap_mono, (cum_x, cum_y), lab)       # v9.2 P1: labels of THIS frame''')
edit("detect_demo.py", '''                    fmask_seq = df.seq
                    fmask = depth_est.floor_mask_for(fs.lab if fs is not None else None,''',
     '''                    fmask_seq = df.seq
                    pair_lab, pair_why = lab_hist.match(df.t_cap, df.shift) if fs is not None else (None, "no floor model")
                    if fs is not None and pair_lab is None and lab_hist.rejected % 20 == 1:
                        print(f"{ts()} depth map NOT paired with floor labels ({pair_why}); not used for proposals "
                              f"[{lab_hist.rejected} rejected, {lab_hist.matched} paired]", flush=True)
                    fmask = depth_est.floor_mask_for(pair_lab,''')
edit("detect_demo.py", '''                propw.offer(df, fs.lab, (cum_x, cum_y),''',
     '''                # v9.2 P1: only a depth map with floor labels from the same moment is used
                (propw.offer if pair_lab is not None else (lambda *a, **k: None))(df, pair_lab, (cum_x, cum_y),''')

# ---------------------------------------------------------------- L1
edit("detect_demo.py", '''                hz.set_speech(args.hazard_speak, speaker.enabled and not speaker.muted, mono)      # v9.2 F5''',
     '''                t_hz = time.perf_counter()                                                          # v9.2 L1
                hz.set_speech(args.hazard_speak, speaker.enabled and not speaker.muted, mono)      # v9.2 F5''')
edit("detect_demo.py", '''            stage["depth_use"].append((time.perf_counter() - t_d) * 1000)''',
     '''            if hz is not None:                     # v9.2 L1: the layer's own time, and frame read -> hazard decisions
                stage["hazard"].append((time.perf_counter() - t_hz) * 1000)
                stage["read2hazard"].append((time.monotonic() - t_cap_mono) * 1000)
            stage["depth_use"].append((time.perf_counter() - t_d) * 1000)''')

# ---------------------------------------------------------------- D1 existing warnings
edit("detect_demo.py", '''            self.decision[t.id] = "candidate"
            candidates.append(t)''', '''            if getattr(t, "retry_after", 0.0) > now:      # v9.2 D1: several undelivered attempts -> back off
                self.decision[t.id] = "waiting after undelivered warnings"
                continue
            self.decision[t.id] = "candidate"
            candidates.append(t)''')
edit("detect_demo.py", '''        self.last_repeat = self.repeat_reason(t, now)
        t.alerted = True
        t.last_alert = now''', '''        self.last_repeat = self.repeat_reason(t, now)
        undo = {"t": t, "t_last": t.last_alert, "f_last": self.last_alert, "al": self.alert_last.get(t.id), "now": now}
        t.alerted = True
        t.last_alert = now''')
edit("detect_demo.py", '''        self.alert_last[t.id] = (t.cls, t.box)
        self.last_alert = now
        return t''', '''        self.alert_last[t.id] = (t.cls, t.box)
        self.last_alert = now
        undo["mem"], undo["rec"] = self.memory[-1], self.recent[-1]      # v9.2 D1: what to take back if not delivered
        self._deliv = getattr(self, "_deliv", {})
        self._deliv[t.id] = undo
        for k in list(self._deliv)[:-50]:
            del self._deliv[k]
        return t

    # ---- v9.2 D1: an alert is not a delivered warning -------------------------------------------------------
    def delivery(self, tid, status, now, min_s=1.0):
        """Speech report for the alert of track `tid`. -> 'started' | 'delivered' | 'unspoken' | 'undone' | None."""
        u = getattr(self, "_deliv", {}).get(tid)
        if u is None:
            return None
        if status == "started":
            return "started"
        played = float(status.split(":")[1]) if status.startswith("cut:") else None
        if status == "completed" or (played is not None and played >= min_s):
            self._deliv.pop(tid, None)
            getattr(self, "unspoken", set()).discard(tid)
            return "delivered"
        if status in ("dropped:muted", "dropped:disabled"):
            self.unspoken = getattr(self, "unspoken", set())
            self.unspoken.add(tid)                       # nothing was heard; re-evaluated when the voice returns
            return "unspoken"
        return self.undo_alert(tid, now, status)

    def undo_alert(self, tid, now, why):
        u = getattr(self, "_deliv", {}).pop(tid, None)
        if u is None:
            return None
        t = u["t"]
        t.alerted, t.last_alert = False, u["t_last"]
        if self.last_alert == u["now"]:
            self.last_alert = u["f_last"]
        self.memory = [m for m in self.memory if m is not u["mem"]]
        self.recent = [r for r in self.recent if r is not u["rec"]]
        if u["al"] is None:
            self.alert_last.pop(tid, None)
        else:
            self.alert_last[tid] = u["al"]
        t.undelivered = getattr(t, "undelivered", 0) + 1
        t.retry_after = now + (10.0 if t.undelivered >= 3 else 0.0)
        self.undelivered = getattr(self, "undelivered", 0) + 1
        return "undone"

    def reevaluate_unspoken(self, now):
        """The voice is back: alerts given while it was off are undone for objects STILL in the path (they are then
        alerted through the normal rules, one at a time); for objects that have gone nothing is said."""
        n = 0
        for tid in list(getattr(self, "unspoken", set())):
            if self.is_active(tid):
                n += 1 if self.undo_alert(tid, now, "unspoken while the voice was off") else 0
            else:
                getattr(self, "_deliv", {}).pop(tid, None)
        self.unspoken = set()
        return n''')
edit("detect_demo.py", '''        alert = flt.update(dets, mono, (dx, dy), frame)
        stage["read2decision"]''', '''        while alert_acks:                            # v9.2 D1: speech reports for the existing warnings
            a_tid, a_st = alert_acks.popleft()
            if flt.delivery(a_tid, a_st, mono) == "undone":
                print(f"{ts()} warning for track #{a_tid} NOT delivered ({a_st}): alert undone, the object will be "
                      f"alerted again while it is in the path", flush=True)
        voice_ok = speaker.enabled and not speaker.muted
        if voice_ok and not voice_was_ok:
            n_re = flt.reevaluate_unspoken(mono)
            print(f"{ts()} voice is back: {n_re} obstruction(s) alerted while it was off are still in the path and "
                  f"will be evaluated again", flush=True)
        voice_was_ok = voice_ok
        alert = flt.update(dets, mono, (dx, dy), frame)
        stage["read2decision"]''')
edit("detect_demo.py", '''            speaker.say(text, still_valid=lambda tid=alert.id: flt.is_active(tid), priority=PRIO_WARNING,
                        protect_s=OBSTACLE_PROTECT_S)''', '''            speaker.say(text, still_valid=lambda tid=alert.id: flt.is_active(tid), priority=PRIO_WARNING,
                        protect_s=OBSTACLE_PROTECT_S,
                        on_result=lambda st, tid=alert.id: alert_acks.append((tid, st)))          # v9.2 D1''')

# ---------------------------------------------------------------- S1 drift in identity revival
edit("hazard_layer.py", '''            self.dead.append([t, now, 0.0])''',
     '''            c0 = getattr(self, "_cum", (0.0, 0.0))
            self.dead.append([t, now, 0.0, [c0[0], c0[0], c0[1], c0[1]]])     # v9.2 S1: + camera excursion since death''')
edit("hazard_layer.py", '''        for w in self.warned_regions:
            w[5][0], w[5][1] = min(w[5][0], cum[0]), max(w[5][1], cum[0])''',
     '''        for dd in self.dead:                         # v9.2 S1
            e = dd[3]
            e[0], e[1], e[2], e[3] = min(e[0], cum[0]), max(e[1], cum[0]), min(e[2], cum[1]), max(e[3], cum[1])
        for w in self.warned_regions:
            w[5][0], w[5][1] = min(w[5][0], cum[0]), max(w[5][1], cum[0])''')
edit("hazard_layer.py", '''                t, t_d, mv = dd''', '''                t, t_d = dd[0], dd[1]
                mv = max(dd[2], dd[3][1] - dd[3][0], dd[3][3] - dd[3][2])     # v9.2 S1: summed movement OR net excursion''')
print("dev_v92: part 2 source changes applied")


# ---------------------------------------------------------------- T1 tests
def tedit(fn, old, new):
    p = os.path.join(D, "tests", fn)
    s = open(p).read()
    assert s.count(old) == 1, f"{fn}: anchor found {s.count(old)} times:\\n{old[:120]}"
    open(p, "w").write(s.replace(old, new))


# test_v75: failing exit status (the earlier pass skipped it because the file contains sys.exit() inside a snippet)
tedit("test_v75.py", '''print("ALL PASSED" if not fails else f"{fails} FAILED")''', '''_buildroot.finish(fails)''')
# test_v75 7f / 7d. Established by the owner (2026-11-15): status messages are not said in the old voice; warnings
# are, at once, when Buddy's voice has no file. KEPT: the warning must start within 300 ms, first, and be deferred
# behind nothing. CHANGED: the status sentence is no longer expected to be spoken in the old voice.
tedit("test_v75.py", '''time.sleep(2.5)
sw.close()
said = [t_ for e, t_ in sw.log if e == "say"]''', '''time.sleep(9.5)
sw.close()
said = [t_ for e, t_ in sw.log if e == "say"]''')
tedit("test_v75.py", '''      lat < 300 and said[:1] == ["Obstacle ahead"] and "new status sentence" in said and ("deferred", "new status sentence") in sw.log,''',
      '''      lat < 300 and said[:1] == ["Obstacle ahead"] and ("old_voice", "Obstacle ahead") in sw.log
      and ("deferred", "new status sentence") in sw.log
      and "new status sentence" not in said and ("no_buddy_audio", "new status sentence") in sw.log,   # v9.2: owner 2026-11-15''')
# test_speaker 2 and 4. Established by the owner (2026-11-15 12:30): a Buddy message never plays automatically after a
# warning. KEPT: the warning plays, uninterrupted and undelayed. CHANGED: the chat is not expected to play afterwards.
tedit("test_speaker.py", '''check("chat waits until the warning has finished", order == ["Obstacle ahead", "buddy remark"], sp.log)''',
      '''check("the warning plays; a Buddy remark arriving during it is dropped, not played afterwards (v9.1 B1)",
      order == ["Obstacle ahead"] and ("buddy_dropped", "buddy remark") in sp.log, sp.log)''')
tedit("test_speaker.py", '''check("queue full: warning kept, a chat message dropped", "Obstacle ahead" in queued and (sp.dropped_full >= 1
      or any(e == "chat_dropped" for e, _ in sp.log)),   # v7.4+: a warning drops waiting chat first''',
      '''check("queue full: warning kept, no chat left in the queue", "Obstacle ahead" in queued and (sp.dropped_full >= 1
      or any(e in ("chat_dropped", "buddy_dropped") for e, _ in sp.log))      # v9.1 B1: chat arriving during a warning
      and not any(q.startswith("chat") for q in queued),                      # is dropped on arrival''')
# test_buddy_v74 4j: same instruction. KEPT: no chat remains queued. CHANGED: the drop may be logged at arrival.
tedit("test_buddy_v74.py", '''      not queued_chat and any(k == "chat_dropped" for k, _ in sp.log), (queued_chat, sp.log[-3:]))''',
      '''      not queued_chat and any(k in ("chat_dropped", "buddy_dropped") for k, _ in sp.log), (queued_chat, sp.log[-3:]))''')
# test_area_v91: the rule is OFF by default now; the test of the rule switches it on. Expectations unchanged.
tedit("test_area_v91.py", '''    h = hl.HazardShadow(1280, 720)
    out, latest, prev = [], None, STILL''', '''    h = hl.HazardShadow(1280, 720)
    h.area_on = True                    # v9.2: the rule is disabled by default; this file tests the rule itself
    out, latest, prev = [], None, STILL''')
print("dev_v92: part 2 test changes applied")


# ====================================================================================================================
# PART 3: defects in PART 2 found by its own regression cases (2026-11-15 14:30), fixed here.
# D1 the filter's Track uses __slots__: setting t.undelivered raised AttributeError (it would have crashed the live
#    loop on the first undelivered alert). The counters now live in the filter, keyed by track id.
# V1 a Buddy-voice substitute that is not a usable file made the warning be DROPPED. A substitute is used only if its
#    file exists; otherwise, and whenever a warning ends up with no usable file, the old voice speaks it.
edit("detect_demo.py", '''            if getattr(t, "retry_after", 0.0) > now:      # v9.2 D1: several undelivered attempts -> back off''',
     '''            if getattr(self, "_retry", {}).get(t.id, 0.0) > now:      # v9.2 D1: several undelivered attempts -> back off''')
edit("detect_demo.py", '''        t.undelivered = getattr(t, "undelivered", 0) + 1
        t.retry_after = now + (10.0 if t.undelivered >= 3 else 0.0)
        self.undelivered = getattr(self, "undelivered", 0) + 1
        return "undone"''', '''        self._undeliv, self._retry = getattr(self, "_undeliv", {}), getattr(self, "_retry", {})
        self._undeliv[tid] = self._undeliv.get(tid, 0) + 1      # (Track has __slots__: kept here, by track id)
        self._retry[tid] = now + (10.0 if self._undeliv[tid] >= 3 else 0.0)
        self.undelivered = getattr(self, "undelivered", 0) + 1
        return "undone"''')
edit("detect_demo.py", '''                        fb = (self.wav_peek or self.wav_for)(cand)
                        if fb:''', '''                        fb = (self.wav_peek or self.wav_for)(cand)
                        if fb and not os.path.isfile(fb):       # a substitute must be a real file
                            fb = None
                        if fb:''')
edit("detect_demo.py", '''                if not old_voice and (fb is None or not os.path.isfile(fb)):
                    self.log.append(("no_buddy_audio", text))''',
     '''                if priority >= PRIO_WARNING and not old_voice and (fb is None or not os.path.isfile(fb)):
                    old_voice = True                         # a warning is never dropped for want of a file
                    self.old_voice_used = getattr(self, "old_voice_used", 0) + 1
                    self.log.append(("old_voice", text))
                    print(f"{ts()} FALLBACK: voice file for \\"{spoken}\\" unusable - spoken in the OLD voice", flush=True)
                if not old_voice and (fb is None or not os.path.isfile(fb)):
                    self.log.append(("no_buddy_audio", text))''')
print("dev_v92: part 3 corrections applied")
