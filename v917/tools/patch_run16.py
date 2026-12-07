#!/usr/bin/env python3
"""v9.17 change 16 (owner, 26 Nov 2026): DEMO MODE. New option --demo-mode (OFF unless given; demo.sh gives it unless
~/safestep/config/demo_mode says "off"). With it: fault messages are written to the log only (not spoken, not shown),
the start always says "SafeStep ready.", Buddy describes the scene plainly and says a distance only when a reading
exists. Without the option every changed line takes the old branch. Run from the v917 folder."""


def sub(p, old, new, n=1):
    s = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
    assert s.count(old) == n, (p, old[:70], s.count(old))
    open(p, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))


# ------------------------------------------------------------------------------------------------ detect_demo.py
d = "src/detect_demo.py"
sub(d, '''def voice_text_startup(failed):
    return "SafeStep started with problems: "''', '''# --- demo mode (owner 26 Nov 2026): --demo-mode, OFF unless the option is given ---------------------------------
# ON: fault / degraded messages go to the LOG only (never spoken, never drawn). Obstacle, sensor-distance and water
# warnings are NOT touched. OFF: every line below takes the old branch.
DEMO_MODE = False
DEMO_LABEL = "SafeStep v9.17 prototype - not validated for walking"


def startup_text(failed, demo=False):
    """What is said at the start: the list of failed parts, or 'SafeStep ready.' (always in demo mode)."""
    return "SafeStep ready." if (demo or not failed) else voice_text_startup(failed)


def demo_object_facts(t, frame_w, track_dist, scale=1.0):
    """Demo mode, for Buddy's scene answer: where the object is across the picture (cx 0..1) and its distance
    reading IF one exists (camera depth estimate x scale, 0-5 m as for --speak-distance). No reading -> no key:
    a number is never made up."""
    out = {"cx": round((t.box[0] + t.box[2]) / 2.0 / max(1, frame_w), 3)}
    z = (track_dist.get(t.id) or (None,))[0]
    try:
        m = float(z) * float(scale)
    except (TypeError, ValueError):
        return out
    if 0.0 < m <= 5.0:
        out["dist_m"] = round(m, 2)
    return out


def voice_text_startup(failed):
    return "SafeStep started with problems: "''')
sub(d, '''    cv2.putText(frame, "walking corridor (image region, not a verified path)",''',
    '''    cv2.putText(frame, "walking corridor" if DEMO_MODE else "walking corridor (image region, not a verified path)",''')
sub(d, '''             f"{speaker.dropped_stale}, left corridor {speaker.dropped_invalid}, cut short {speaker.cut_short}")
''', '''             f"{speaker.dropped_stale}, left corridor {speaker.dropped_invalid}, cut short {speaker.cut_short}")
    if DEMO_MODE:
        vline = f"{vstate} | last: \\"{speaker.last_text}\\""
''')
sub(d, '''    cv2.putText(frame, "PRELIMINARY image-based alert filter: no distance, no clear-path claims. m mute, s stop, q quit",
                (10, frame.shape[0] - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)''',
    '''    if not DEMO_MODE:
        cv2.putText(frame, "PRELIMINARY image-based alert filter: no distance, no clear-path claims. m mute, s stop, q quit",
                    (10, frame.shape[0] - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)''')
sub(d, '''def main():
    ap = argparse.ArgumentParser()''', '''def main():
    global DEMO_MODE
    ap = argparse.ArgumentParser()''')
sub(d, '''    ap.add_argument("--guide", action="store_true",
                    help="v9.17: end camera obstacle warnings''', '''    ap.add_argument("--demo-mode", action="store_true",
                    help="owner 26 Nov: fault / degraded messages go to the log only (not spoken, not drawn); the "
                         "start says 'SafeStep ready.'. Obstacle warnings unchanged. OFF by default")
    ap.add_argument("--guide", action="store_true",
                    help="v9.17: end camera obstacle warnings''')
sub(d, '''    args = ap.parse_args()

    startup = []                                     # (component, ok, detail)''', '''    args = ap.parse_args()
    DEMO_MODE = bool(args.demo_mode)
    if DEMO_MODE:
        print(f"{ts()} DEMO MODE ON: fault and degraded messages are written to THIS LOG only (not spoken, not "
              f"shown on the screen). Obstacle, sensor and water warnings are spoken as usual.", flush=True)

    startup = []                                     # (component, ok, detail)''')
sub(d, '''            speaker.say("Camera not available. SafeStep cannot see.", priority=PRIO_URGENT)''',
    '''            if DEMO_MODE:
                print(f"{ts()} DEMO MODE: NOT spoken (log only): Camera not available. SafeStep cannot see.", flush=True)
            else:
                speaker.say("Camera not available. SafeStep cannot see.", priority=PRIO_URGENT)''')
sub(d, '''    if failed:
        speaker.say(voice_text_startup([c for c, _ in failed]), priority=PRIO_WARNING)
    else:
        speaker.say("SafeStep ready.", priority=PRIO_STATUS)''', '''    if failed and not DEMO_MODE:
        speaker.say(voice_text_startup([c for c, _ in failed]), priority=PRIO_WARNING)
    else:
        if failed:
            print(f"{ts()} DEMO MODE: NOT spoken (log only): {voice_text_startup([c for c, _ in failed])}", flush=True)
        speaker.say(startup_text([c for c, _ in failed], DEMO_MODE), priority=PRIO_STATUS)''')
sub(d, '''            if kind == "problem":
                # camera failures are urgent (SafeStep is blind); "running slowly" is an ordinary warning''',
    '''            if DEMO_MODE:
                continue                             # demo mode: the HEALTH line above is the record; not spoken
            if kind == "problem":
                # camera failures are urgent (SafeStep is blind); "running slowly" is an ordinary warning''')
sub(d, '''    dm = DegradedManager(speaker, reminder_s=args.degraded_reminder, known=current_problems())''',
    '''    # demo mode: no speaker -> DEGRADED / RECOVERED / reminder lines are still logged, nothing is said
    dm = DegradedManager(None if DEMO_MODE else speaker, reminder_s=args.degraded_reminder, known=current_problems())''')
sub(d, '''        if cur:
            names = sorted({DegradedManager.component(c.split(":")[0] + ":") for c in current_problems()}''',
    '''        if cur and not DEMO_MODE:
            names = sorted({DegradedManager.component(c.split(":")[0] + ":") for c in current_problems()}''')
sub(d, '''                z, zwhy = track_dist[t.id]
                txt = f"~{z:.1f} m est." if z is not None else "dist ?"''', '''                z, zwhy = track_dist[t.id]
                if DEMO_MODE and z is None:
                    continue                         # demo mode: no reading -> nothing is shown
                txt = (f"~{z:.1f} m" if DEMO_MODE else f"~{z:.1f} m est.") if z is not None else "dist ?"''')
sub(d, '''            cv2.putText(frame, dline[:120], (10, 92 if not problems else 128), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                        (255, 255, 0) if dstat == "ok" else (0, 165, 255), 2)''',
    '''            if not DEMO_MODE:
                cv2.putText(frame, dline[:120], (10, 92 if not problems else 128), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                            (255, 255, 0) if dstat == "ok" else (0, 165, 255), 2)''')
sub(d, '''        cv2.putText(frame, VERSION_LABEL, (10, h_ - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 255, 255), 2)
        if problems:''', '''        cv2.putText(frame, DEMO_LABEL if DEMO_MODE else VERSION_LABEL, (10, h_ - 10), cv2.FONT_HERSHEY_SIMPLEX,
                    0.65, (255, 255, 255), 2)
        if problems and not DEMO_MODE:''')
sub(d, '''            cv2.putText(frame, f"ESP32 sensors (separate from camera): {snap['link']}",''',
    '''            cv2.putText(frame, "Close-range sensors" if DEMO_MODE
                        else f"ESP32 sensors (separate from camera): {snap['link']}",''')
sub(d, '''                txt = f"S{k} {sv['label']:<5} " + (f"{sv['mm']} mm" if sv["state"] == "ok"
                                                    else f"unknown ({SensorMonitor.STATE_TEXT[sv['state']]})")
                col = ((0, 0, 255) if sv["state"] == "ok" and sv["mm"] < sensors.near_mm else
                       (255, 255, 255) if sv["state"] == "ok" else (0, 165, 255))''',
    '''                txt = f"S{k} {sv['label']:<5} " + (f"{sv['mm']} mm" if sv["state"] == "ok" else "--" if DEMO_MODE
                                                    else f"unknown ({SensorMonitor.STATE_TEXT[sv['state']]})")
                col = ((0, 0, 255) if sv["state"] == "ok" and sv["mm"] < sensors.near_mm else
                       (255, 255, 255) if sv["state"] == "ok" else
                       (160, 160, 160) if DEMO_MODE else (0, 165, 255))''')
sub(d, '''                cv2.putText(frame, f"hazard layer: {hz.state[:60]}", (10, frame.shape[0] - 70),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 200), 1)
            cv2.putText(frame, "magenta P = depth-geometry proposal (log only, never spoken)"
                        + (f" - OFF: {propw.failed}" if propw.failed else ""),
                        (10, frame.shape[0] - 52), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 200), 1)''',
    '''                if not DEMO_MODE:
                    cv2.putText(frame, f"hazard layer: {hz.state[:60]}", (10, frame.shape[0] - 70),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 200), 1)
            if not DEMO_MODE:
                cv2.putText(frame, "magenta P = depth-geometry proposal (log only, never spoken)"
                            + (f" - OFF: {propw.failed}" if propw.failed else ""),
                            (10, frame.shape[0] - 52), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 200), 1)''')
sub(d, '''            cv2.putText(frame, "floor: green outline = floor, orange = step/stairs (model estimate)",''',
    '''            cv2.putText(frame, "floor: green outline = floor, orange = step/stairs"
                        + ("" if DEMO_MODE else " (model estimate)"),''')
sub(d, '''                    frame.shape[1], cam_now, problems, snap, PRIO_WARNING)''',
    '''                    frame.shape[1], cam_now, problems, snap, PRIO_WARNING,
                    extra=(lambda t: demo_object_facts(t, frame.shape[1], track_dist, args.distance_scale))
                    if DEMO_MODE else None)''')

# ------------------------------------------------------------------------------------------------- buddy_link.py
k = "src/buddy_link.py"
sub(k, '''                sensor_snap, prio_warning):''', '''                sensor_snap, prio_warning, extra=None):''')
sub(k, '''        objects.append({"name": name, "label_raw": labels[t.cls], "pos": position_word(t.box, frame_w),
                        "in_path": bool(inside), "alerted": bool(t.alerted)})''',
    '''        obj = {"name": name, "label_raw": labels[t.cls], "pos": position_word(t.box, frame_w),
               "in_path": bool(inside), "alerted": bool(t.alerted)}
        if extra is not None:                        # demo mode only: finer position, distance reading if any
            try:
                obj.update(extra(t) or {})
            except Exception:  # noqa: BLE001
                pass
        objects.append(obj)''')

# ------------------------------------------------------------------------------------------------- supervisor.py
s = "src/supervisor.py"
sub(s, '''    if args.no_speak:
        log(f"(would say) {text}")
        return''', '''    if args.no_speak:
        log(f"(would say) {text}")
        return
    if getattr(args, "demo_mode", False):            # owner 26 Nov: fault messages in the log only
        log(f"(demo mode: NOT said, log only) {text}")
        return''')
sub(s, '''    ap.add_argument("--demo-cmd", help="tests: replace the demo command (space-separated)")''',
    '''    ap.add_argument("--demo-mode", action="store_true",
                    help="owner 26 Nov: fault messages are logged, not spoken or shown; Buddy describes the scene "
                         "plainly (OFF by default; demo.sh gives it unless ~/safestep/config/demo_mode says off)")
    ap.add_argument("--demo-cmd", help="tests: replace the demo command (space-separated)")''')
sub(s, '''                               + (["--guide"] if a.guide else []), a.log_dir, nice=10))''',
    '''                               + (["--guide"] if a.guide else [])
                               + (["--demo-mode"] if a.demo_mode else []), a.log_dir, nice=10))''')
sub(s, '''                + (["--buddy-resume"] if a.converse else [])''', '''                + (["--buddy-resume"] if a.converse else [])
                + (["--demo-mode"] if a.demo_mode else [])           # 26 Nov: nothing is added without the flag''')

# --------------------------------------------------------------------------------------------- buddy/responders.py
r = "src/buddy/responders.py"
sub(r, '''def status_report(state, now, stt_ok, llm_ok, tof_state=None):
    p = state_problem(state, now)''', '''def status_report(state, now, stt_ok, llm_ok, tof_state=None, demo=False):
    if demo:                                         # demo mode: no fault list (it is in the log)
        return " ".join(["SafeStep is running."] + (["Voice commands on."] if stt_ok else [])
                        + (["Conversation on."] if llm_ok else []))
    p = state_problem(state, now)''')
sub(r, '''def scene_description(state, now, simple=False):
    p = state_problem(state, now)''', '''def scene_description(state, now, simple=False, demo=False):
    if demo:
        return demo_scene(state, now)
    p = state_problem(state, now)''')
sub(r, '''def find_answer(state, now, word, label):
    """'Do you see a chair?' from the camera state: the detector's current label is enough to say 'what looks like'."""
    p = state_problem(state, now)''', '''def find_answer(state, now, word, label, demo=False):
    """'Do you see a chair?' from the camera state: the detector's current label is enough to say 'what looks like'."""
    if demo:
        return demo_find(state, now, word, label)
    p = state_problem(state, now)''')
sub(r, '''def guide_answer(state, now):
    """'Can you guide me?' Uses''', '''def guide_answer(state, now, demo=False):
    """'Can you guide me?' Uses''')
sub(r, '''so Buddy and the warnings never disagree. Never says the way is clear."""
    p = state_problem(state, now)''', '''so Buddy and the warnings never disagree. Never says the way is clear."""
    if demo:
        return demo_guide(state, now)
    p = state_problem(state, now)''')
sub(r, '''    return f"There is what looks like {what} {where}, and I can't find an open side. Please pause."
''', '''    return f"There is what looks like {what} {where}, and I can't find an open side. Please pause."


# --- demo mode (owner 26 Nov 2026; Buddy started with --demo-mode). OFF: none of this is reached. ----------------
# Plain wording: what the camera shows and where. No fault, sensor-state or "it can be wrong" sentences (faults are
# in the log). A distance is said ONLY when the state carries a reading for that object; nothing is ever invented.
DEMO_NO_VIEW = "I can't see anything right now."


def _demo_ok(state, now):
    return state is not None and not state_problem(state, now) and not state.get("camera_problems")


def _demo_where(o):
    cx = o.get("cx")
    if isinstance(cx, (int, float)) and not isinstance(cx, bool):
        return ("to your left" if cx < 0.2 else "ahead, a little to your left" if cx < 0.4 else
                "ahead" if cx <= 0.6 else "ahead, a little to your right" if cx <= 0.8 else "to your right")
    return {"ahead": "ahead", "left": "to your left", "right": "to your right"}.get(o.get("pos"), "in view")


def _demo_dist(o):
    """', about 1.8 metres away' from the object's own reading (dist_m), '' when there is none."""
    z = o.get("dist_m")
    if isinstance(z, bool) or not isinstance(z, (int, float)) or not (0.05 <= z <= 5.0):
        return ""
    m = round(float(z), 1)
    if m < 1.0:
        return f", about {max(10, int(round(m * 100)))} centimetres away"
    return f", about {m:g} metre{'' if m == 1 else 's'} away"


def _demo_sorted(objs):
    order = {"ahead": 0, "left": 1, "right": 2}
    return sorted(objs, key=lambda o: (not o.get("in_path"), order.get(o.get("pos"), 3)))


def demo_scene(state, now):
    if not _demo_ok(state, now):
        return DEMO_NO_VIEW
    items, unnamed = [], {}
    for o in _demo_sorted(state.get("objects") or []):
        where = _demo_where(o)
        if not o.get("name"):
            unnamed[where] = unnamed.get(where, 0) + 1
            continue
        item = f"{_a(o['name'])} {where}{_demo_dist(o)}"
        if item not in items:
            items.append(item)
    for where, k in unnamed.items():
        items.append(("an obstacle" if k == 1 else f"{k} obstacles") + " " + where)
    if not items:
        parts = ["I don't see anything in front of you right now."]
    else:
        def there(x, also=""):
            return ("There are" if x[:1].isdigit() else "There is") + also + " " + x + "."
        parts = [there(items[0])] + [there(x, " also") for x in items[1:3]]
        if len(items) > 3:
            parts.append(f"And {len(items) - 3} more.")
    close = _close_sensors(state)
    if close:
        parts.append("Something is very close on the " + ", ".join(sorted({l for l, _ in close})) + " side.")
    return " ".join(parts)


def demo_find(state, now, word, label):
    if not _demo_ok(state, now):
        return DEMO_NO_VIEW
    if label is None:
        return f"I don't know how to spot {_a(word)}. Ask me what is in front of you."
    if label == "*":
        return demo_scene(state, now)
    labels = BAG_LABELS if label in BAG_LABELS else (label,)
    hits = _demo_sorted([o for o in (state.get("objects") or [])
                         if (o.get("label_raw") in labels or o.get("name") in labels)])
    if not hits:
        return f"I don't see {_a(word)} right now."
    o = hits[0]
    out = f"Yes, there is {_a(word)} {_demo_where(o)}{_demo_dist(o)}."
    if o.get("in_path"):
        out += " It is in your path."
    if len(hits) > 1:
        out += f" I see {len(hits) - 1} more."
    return out


def demo_guide(state, now):
    if not _demo_ok(state, now):
        return "I can't guide you right now. Please pause."
    g = state.get("guide")
    in_path = [o for o in (state.get("objects") or []) if o.get("in_path")]
    if g is None:
        return demo_scene(state, now)
    if not g.get("obstacle") and not in_path:
        return "I don't see an obstacle in your path right now. Go slowly and listen for my warnings."
    name = g.get("name") or next((o.get("name") for o in in_path if o.get("name")), None)
    where = _where_words(g.get("where") or (in_path[0].get("pos") if in_path else "ahead"))
    if name == "step or stairs":
        return f"There is a step or stairs {where}. Please stop."
    what = _a(name) if name else "an obstacle"
    side = g.get("side") if g.get("obstacle") else None
    if side in ("left", "right"):
        return f"There is {what} {where}. The floor on your {side} looks open, so move {side}, slowly."
    return f"There is {what} {where}. Please pause."
''')

# ------------------------------------------------------------------------------------------------- buddy/buddy.py
b = "src/buddy/buddy.py"
sub(b, '''def converse_route(text, sess, extra=()):''', '''DEMO_DIST_RX = _re.compile(r"\\bhow (far|close|near)\\b.*\\b(it|that|this|chair|person|obstacle|thing|object|table|"
                           r"door|wall|me|ahead|front|away)\\b|\\bdistance to (it|that|this|the \\w+)\\b")


def converse_route(text, sess, extra=(), demo=False):''')
sub(b, '''    i = R.classify(text, sess.last_intent, sess.since_intent(), extra)
    return i if i in LIVE_TOOLS else "chat"''', '''    i = R.classify(text, sess.last_intent, sess.since_intent(), extra)
    if demo and i not in LIVE_TOOLS and DEMO_DIST_RX.search((text or "").lower()):
        return "scene"                 # demo mode: "how far is it" -> the scene answer (distance only if read)
    return i if i in LIVE_TOOLS else "chat"''')
sub(b, '''        intent = converse_route(q, self.sess, self.extra)''',
    '''        intent = converse_route(q, self.sess, self.extra, getattr(self.a, "demo_mode", False))''')
sub(b, '''    def handle_intent(self, intent, text=""):
        now = time.monotonic()
        st = self.state()''', '''    def handle_intent(self, intent, text=""):
        now = time.monotonic()
        st = self.state()
        dm = bool(getattr(self.a, "demo_mode", False))     # owner 26 Nov: plain answers, faults only in the log''')
sub(b, '''                self.reply("scene", R.scene_description(st, now, simple=True))''',
    '''                self.reply("scene", R.scene_description(st, now, simple=True, demo=dm))''')
sub(b, '''            rep = R.status_report(st, now, self.vosk_model is not None, self.llm_ok, self.tof_summary())
            rep += f" Conversation filter: {self.a.filter_mode}."''',
    '''            rep = R.status_report(st, now, self.vosk_model is not None, self.llm_ok, self.tof_summary(), demo=dm)
            if dm:
                log("DEMO MODE status asked; full report (log only): " + R.status_report(
                    st, now, self.vosk_model is not None, self.llm_ok, self.tof_summary()))
            else:
                rep += f" Conversation filter: {self.a.filter_mode}."''')
sub(b, '''            self.reply(intent, R.scene_description(st, now), user_text=text, in_history=self.conv)''',
    '''            self.reply(intent, R.scene_description(st, now, demo=dm), user_text=text, in_history=self.conv)''')
sub(b, '''            self.reply(intent, R.find_answer(st, now, word, label), user_text=text, in_history=self.conv)''',
    '''            self.reply(intent, R.find_answer(st, now, word, label, demo=dm), user_text=text, in_history=self.conv)''')
sub(b, '''            self.reply(intent, R.guide_answer(st, now), user_text=text, in_history=self.conv)''',
    '''            self.reply(intent, R.guide_answer(st, now, demo=dm), user_text=text, in_history=self.conv)''')
sub(b, '''    ap.add_argument("--guide", action="store_true",
                    help="v9.17: answer 'can you guide me' from the demo's side choice (the demo needs --guide too)")''',
    '''    ap.add_argument("--guide", action="store_true",
                    help="v9.17: answer 'can you guide me' from the demo's side choice (the demo needs --guide too)")
    ap.add_argument("--demo-mode", action="store_true",
                    help="owner 26 Nov: scene / find / guide answers in plain words, no fault or limit sentences; "
                         "a distance only when the demo publishes a reading (OFF by default)")''')
print("patched")

# NOTE 26 Nov: after the first suite run two things were changed BY HAND in src (not by this script):
# buddy_link.py was put back unchanged (an older test needs it identical to v9.16) and the extra object facts
# are added in detect_demo.py by demo_enrich(); the distance scale is not used. src/ is the truth.
