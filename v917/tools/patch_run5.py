#!/usr/bin/env python3
"""v9.17 fix 5 (owner 25 Nov, evening): Buddy as a general conversational assistant, in conversation mode only.
  - every sentence goes to the model (new prompt); only live tools stay: camera scene / find / guide, weather;
    controls: hey buddy, bye, stop. Fixed answers and safety-word intents no longer catch questions.
  - never silent: not understood or model failure -> "Sorry, I didn't catch that. Can you repeat?"
  - warnings interrupt Buddy; Buddy's answer waits / is said again afterwards (demo: --buddy-resume)
  - the microphone stays open during warnings; the warning's own words are removed from what was heard
  - 6 turns of history, context 2048, answers up to about 3 sentences
Run from the v917 folder: python tools/patch_run5.py"""


def sub(p, old, new, n=1):
    s = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
    assert s.count(old) == n, (p, old[:70], s.count(old))
    open(p, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))


# ------------------------------------------------------------------------------------------------ detect_demo.py
d = "src/detect_demo.py"
sub(d, r'''            self.log.append(("buddy_dropped", text))
            print(f"{ts()} Buddy message dropped (a warning is playing or queued): {text[:60]}", flush=True)
            return
''', r'''            if not getattr(self, "buddy_resume", False):
                self.log.append(("buddy_dropped", text))
                print(f"{ts()} Buddy message dropped (a warning is playing or queued): {text[:60]}", flush=True)
                return
            # v9.17 --buddy-resume (owner 25 Nov): the answer waits behind the warning instead of being lost
            max_age = max(max_age or 0.0, 45.0)
            self.log.append(("buddy_waits", text))
            print(f"{ts()} Buddy message waits behind a warning", flush=True)
''')
sub(d, r'''                self.items = [it for it in self.items
                              if not (it[0] == PRIO_CHAT or (it[0] == PRIO_STATUS and it[7] is not None))]''',
    r'''                self.items = [it for it in self.items if getattr(self, "buddy_resume", False)
                              or not (it[0] == PRIO_CHAT or (it[0] == PRIO_STATUS and it[7] is not None))]''')
sub(d, r'''                self.log.append(("resume", item[3]))
                print(f"{ts()} will repeat after the warning: {item[3]}", flush=True)
''', r'''                self.log.append(("resume", item[3]))
                print(f"{ts()} will repeat after the warning: {item[3]}", flush=True)
            # v9.17 --buddy-resume (owner 25 Nov): a Buddy answer cut by a warning is said again, from its start,
            # after the warning (at most twice per answer)
            br = getattr(self, "buddy_resumes", {})
            if (getattr(self, "buddy_resume", False) and item is not None and item[0] <= PRIO_STATUS
                    and item[7] is not None and priority >= PRIO_WARNING and br.get(item[3], 0) < 2
                    and all(it[3] != item[3] for it in self.items)):
                br[item[3]] = br.get(item[3], 0) + 1
                self.buddy_resumes = dict(list(br.items())[-20:])
                with self.cv:
                    self.seq += 1
                    self.items.append((item[0], time.monotonic(), self.seq) + tuple(item[3:6]) + (45.0, item[7]))
                    self.cv.notify()
                self.log.append(("buddy_resume", item[3]))
                print(f"{ts()} Buddy's answer will be said again after the warning", flush=True)
''')
sub(d, r'''            write_json_atomic(self.speaking_file, {"speaking": True, "t_mono": self.current_start,
                                                   "prio": priority})''',
    r'''            write_json_atomic(self.speaking_file, {"speaking": True, "t_mono": self.current_start,
                                                   "prio": priority,       # v9.17: Buddy removes a warning's echo
                                                   "text": text if priority >= PRIO_WARNING else ""})''')
sub(d, r'''            write_json_atomic(self.speaking_file, {"speaking": False, "t_mono": time.monotonic(), "prio": priority})''',
    r'''            write_json_atomic(self.speaking_file, {"speaking": False, "t_mono": time.monotonic(), "prio": priority,
                                                   "text": text if priority >= PRIO_WARNING else ""})''')
sub(d, r'''    ap.add_argument("--guide", action="store_true",''',
    r'''    ap.add_argument("--buddy-resume", action="store_true",
                    help="v9.17 (owner 25 Nov), OFF by default: a Buddy answer waits behind a warning and is said "
                         "again after a warning cut it, instead of being dropped")
    ap.add_argument("--guide", action="store_true",''')
sub(d, r'''    speaker.muted = args.start_muted
''', r'''    speaker.muted = args.start_muted
    speaker.buddy_resume = bool(args.buddy_resume)
''')

# -------------------------------------------------------------------------------------------------- supervisor.py
s = "src/supervisor.py"
sub(s, r'''"-t", "3", "-c", "1024",''', r'''"-t", "3", "-c", "2048" if a.converse else "1024",''')
sub(s, r'''                + (["--guide"] if a.guide else [])                    # v9.17: nothing is added without the flag
''', r'''                + (["--guide"] if a.guide else [])                    # v9.17: nothing is added without the flag
                + (["--buddy-resume"] if a.converse else [])
''')

# ------------------------------------------------------------------------------------------------------ safety.py
f = "src/buddy/safety.py"
sub(f, r'''def clock_note(t=None):''', r'''# v9.17 (owner 25 Nov, evening): conversation mode. Buddy is a general assistant; SafeStep knowledge is an extra.
SYSTEM_PROMPT_CONVERSE = (
    "You are Buddy, a warm, patient voice assistant for a blind or low-vision user. You are part of SafeStep, a "
    "wearable device, and you talk like a friendly, helpful person. "
    "Answer any question the user asks: general knowledge, how-to help, advice, small talk, jokes, the time and "
    "the date. Give short, clear spoken answers of one to three sentences in plain words, with no lists, symbols "
    "or emoji. Give a longer answer only when the user asks for more. "
    "Use the earlier turns of this conversation to understand follow-up questions. "
    "When asked who you are, introduce yourself as Buddy, the voice assistant of SafeStep, and say what you can "
    "help with. "
    "You cannot see. Never describe what is around the user as if you could see it. If the user asks you to "
    "describe something visual, say that you are describing it from general knowledge and not from sight. "
    "What the camera sees right now, guidance around an obstacle and the weather are answered by SafeStep's live "
    "tools, and those answers appear in this conversation. You cannot judge whether it is safe to walk or to "
    "cross; SafeStep's spoken warnings do that. "
    "If you do not know something, say so plainly instead of guessing. Never refuse ordinary conversation, and do "
    "not repeat an earlier answer word for word. "
    "Facts about SafeStep: it is a student prototype of a wearable assistant for people who are blind or have "
    "low vision. A small computer, a Jetson Orin Nano, looks through a camera, recognises objects and the floor, "
    "and speaks short warnings such as 'Chair ahead. Please pause.' through a speaker. A sensor unit with four "
    "distance sensors, left, right, front and back, and a water probe warns about very close things and water. "
    "You, Buddy, are a small AI language model that runs on the device itself without the internet; only the "
    "weather needs the internet. SafeStep is not yet proven for walking alone."
)


def clock_note(t=None):''')

# ------------------------------------------------------------------------------------------------------- buddy.py
b = "src/buddy/buddy.py"
sub(b, r'''def converse_step(awake, text, conf=1.0, min_conf=0.5):''', r'''SORRY = "Sorry, I didn't catch that. Can you repeat?"
LIVE_TOOLS = ("scene", "find", "guide", "weather", "stop")


def converse_route(text, sess, extra=()):
    """Conversation mode (owner 25 Nov): every sentence is for the model ('chat') except the live tools - what
    the camera sees, guidance, the weather - and 'stop'. No fixed answers, no safety-word intents."""
    sess.learn_name(text)
    i = R.classify(text, sess.last_intent, sess.since_intent(), extra)
    return i if i in LIVE_TOOLS else "chat"


def strip_echo(text, alert):
    """What the user said when a warning was playing at the same time: the warning's own words, heard through the
    loudspeaker, are taken out. -> the remaining text, or '' when (almost) nothing but the warning was heard."""
    norm = lambda s_: "".join(c if c.isalnum() or c == " " else " " for c in (s_ or "").lower()).split()   # noqa: E731
    h, a = norm(text), norm(alert)
    if not h or not a:
        return " ".join(h)
    keep = [True] * len(h)
    for i in range(len(h)):                          # contiguous runs of 2+ words that are in the warning
        for j in range(len(a)):
            k = 0
            while i + k < len(h) and j + k < len(a) and h[i + k] == a[j + k]:
                k += 1
            if k >= 2:
                for x in range(i, i + k):
                    keep[x] = False
    rest = [w for w, kp in zip(h, keep) if kp]
    near = set(a) | {"a", "the", "head", "had", "of", "is", "and", "obstacles", "pores", "paws", "pours", "polls"}
    novel = [w for w in rest if w not in near]
    if WAKE_RX.search(" ".join(rest)) or BYE_RX.search(" ".join(rest)):
        return " ".join(rest)
    return " ".join(rest) if len(novel) >= 3 else ""


def converse_step(awake, text, conf=1.0, min_conf=0.5):''')
sub(b, r'''def ask_model(url, sess, text, max_tokens=70, timeout=30.0):''',
    r'''def ask_model(url, sess, text, max_tokens=70, timeout=30.0, system=None):''')
sub(b, r'''    t0 = time.monotonic()
    raw = _llm(url, sess.messages(safety.SYSTEM_PROMPT, text, extra_system=safety.clock_note()), max_tokens, timeout)''',
    r'''    t0 = time.monotonic()
    system = system or safety.SYSTEM_PROMPT
    raw = _llm(url, sess.messages(system, text, extra_system=safety.clock_note()), max_tokens, timeout)''')
sub(b, r'''        msgs = [{"role": "system", "content": safety.SYSTEM_PROMPT},
                {"role": "system", "content": safety.clock_note()}]''',
    r'''        msgs = [{"role": "system", "content": system},
                {"role": "system", "content": safety.clock_note()}]''')
sub(b, r'''        self.sess = Session(max_turns=4)             # this conversation only, RAM only (4: replay latency)''',
    r'''        self.conv = bool(getattr(a, "converse", False))          # v9.17 conversation mode
        self.system = safety.SYSTEM_PROMPT_CONVERSE if self.conv else safety.SYSTEM_PROMPT
        self.t_sorry = -1e9
        self.sess = Session(max_turns=6 if self.conv else 4)     # this conversation only, RAM only''')
sub(b, r'''        self.lead_in = "Buddy,"
''', r'''        self.lead_in = "" if self.conv else "Buddy,"             # in a conversation Buddy just answers
''')
sub(b, r'''            body = json.dumps({"messages": [{"role": "system", "content": safety.SYSTEM_PROMPT},
                                            {"role": "user", "content": "Hello."}],''',
    r'''            body = json.dumps({"messages": [{"role": "system", "content": self.system},
                                            {"role": "user", "content": "Hello."}],''')
sub(b, r'''        elif intent == "scene":
            # never in the model context: the model repeated old scene text as if current (replay 01:36)
            self.reply(intent, R.scene_description(st, now))''', r'''        elif intent == "scene":
            # not in the model context outside conversation mode (the model repeated old scene text, replay 01:36)
            self.reply(intent, R.scene_description(st, now), user_text=text, in_history=self.conv)''')
sub(b, r'''        elif intent == "about":                    # v9.17: who Buddy is / what SafeStep is / what Buddy can do
            self.reply(intent, R.ABOUT_TEXT[R.about_topic(text) or "buddy"])
''', r'''        elif intent == "about":                    # v9.17: only outside conversation mode (there the model answers)
            self.reply(intent, R.ABOUT_TEXT[R.about_topic(text) or "buddy"])
''')
sub(b, r'''            self.reply(intent, R.find_answer(st, now, word, label))''',
    r'''            self.reply(intent, R.find_answer(st, now, word, label), user_text=text, in_history=self.conv)''')
sub(b, r'''            self.reply(intent, R.guide_answer(st, now))''',
    r'''            self.reply(intent, R.guide_answer(st, now), user_text=text, in_history=self.conv)''')
sub(b, r'''        if my_turn == self.turn:
            self.reply("weather", out)''', r'''        if my_turn == self.turn:
            self.reply("weather", out, user_text=text, in_history=self.conv)''')
sub(b, r'''        return bool(sp.get("speaking")) or now - float(sp.get("t_mono", -1e9)) < self.a.echo_tail

''', r'''        return bool(sp.get("speaking")) or now - float(sp.get("t_mono", -1e9)) < self.a.echo_tail

    def speaking_state(self, now):
        """('buddy', '') while Buddy's own voice plays (the microphone must not hear Buddy as the user);
        ('alert', its text) while a SafeStep warning plays - the microphone stays OPEN then (owner 25 Nov) and
        the warning's words are removed from what was heard; (None, '') otherwise."""
        if not self.a.speaking_file:
            return None, ""
        try:
            with open(self.a.speaking_file) as f:
                sp = json.load(f)
        except (OSError, ValueError):
            return None, ""
        if not (bool(sp.get("speaking")) or now - float(sp.get("t_mono", -1e9)) < self.a.echo_tail):
            return None, ""
        if int(sp.get("prio", 0)) >= 2:
            return "alert", str(sp.get("text") or "obstacle ahead please pause on your left right very close sensor")
        return "buddy", ""

    def sorry(self, why=""):
        """Never silent (owner 25 Nov): say that the sentence was not understood (at most once in 4 s)."""
        log("not understood" + (f" ({why})" if why else "") + ": saying sorry")
        if time.monotonic() - self.t_sorry > 4.0:
            self.t_sorry = time.monotonic()
            self.say(SORRY, prio="status", max_age=8.0)

''')
sub(b, r'''        self.turn += 1
        if self.sess.touch():
            log("conversation context expired after 10 minutes without talking")
        intent = route(q, self.sess, self.extra)
        if intent == "chat" and (len(q.split()) < 2 or conf < self.a.min_conf):
            if len(q.split()) >= 3:                # a real sentence that was not understood: say so once
                self.say("Sorry, I didn't catch that.", prio="status", max_age=4.0)
            log(f"not sent to the model ({len(q.split())} words, confidence {conf:.2f})")
            return
''', r'''        if self.sess.touch():
            log("conversation context expired after 10 minutes without talking")
        intent = converse_route(q, self.sess, self.extra)
        words = len(q.split())
        if conf < self.a.converse_conf or (intent == "chat" and words < 2 and conf < 0.8):
            self.sorry(f"{words} words, confidence {conf:.2f}")     # an answer being prepared is NOT cancelled
            return
        self.turn += 1
''')
sub(b, r'''                    if self.speaking_now(time.monotonic()):
                        b = bytes(len(b))
''', r'''                    who, wtext = self.speaking_state(time.monotonic())
                    if who == "buddy":
                        b = bytes(len(b))
                    elif who == "alert":             # the microphone stays open; remember what was playing
                        alert_text, alert_t = wtext, time.monotonic()
''')
sub(b, r'''                was_awake = self.awake
                while True:
                    b = p.stdout.read(3200)''', r'''                was_awake = self.awake
                alert_text, alert_t = "", -1e9
                while True:
                    b = p.stdout.read(3200)''')
sub(b, r'''                        if not text:
                            continue
                        ws = [w.get("conf", 0.0) for w in res.get("result", []) if w.get("word") != "[unk]"]
                        self.on_sentence(text, sum(ws) / len(ws) if ws else 0.0)''', r'''                        if not text:
                            continue
                        if alert_text and time.monotonic() - alert_t < 5.0:
                            kept = strip_echo(text, alert_text)
                            if kept != text:
                                log(f"a warning was playing: {len(text.split()) - len(kept.split())} of "
                                    f"{len(text.split())} heard words were the warning's")
                            text = kept
                            if not text:
                                continue
                        ws = [w.get("conf", 0.0) for w in res.get("result", []) if w.get("word") != "[unk]"]
                        self.on_sentence(text, sum(ws) / len(ws) if ws else 0.0)''')
sub(b, r'''        if not self.llm_ok:
            self.say("Conversation is not available yet. You can ask me to repeat the last warning, "
                     "give the status, or describe the scene.", prio="status")
            return
        if not self.busy.acquire(blocking=False):
            self.say("I'm still thinking about your last question.", prio="status", max_age=5.0)
            return
        my_turn = self.turn
        try:
            raw, dt, retried = ask_model(self.a.llm_url, self.sess, text, self.a.max_tokens, self.a.llm_timeout)''',
    r'''        if not self.llm_ok:
            self.say("My conversation part is still starting. Please ask me again in a moment." if self.conv else
                     "Conversation is not available yet. You can ask me to repeat the last warning, "
                     "give the status, or describe the scene.", prio="status")
            return
        my_turn = self.turn
        if self.conv:                              # the newest question is answered; an older one gives way
            if not self.busy.acquire(timeout=25.0):
                self.sorry("still busy with the previous question")
                return
            if my_turn != self.turn:
                self.busy.release()
                return
        elif not self.busy.acquire(blocking=False):
            self.say("I'm still thinking about your last question.", prio="status", max_age=5.0)
            return
        try:
            raw, dt, retried = ask_model(self.a.llm_url, self.sess, text,
                                         max(self.a.max_tokens, 120) if self.conv else self.a.max_tokens,
                                         self.a.llm_timeout, self.system)''')
sub(b, r'''            log(f"conversation failed: {e.__class__.__name__}: {e}")
            self.say("Sorry, I couldn't answer that just now.", prio="status")''',
    r'''            log(f"conversation failed: {e.__class__.__name__}: {e}")
            self.say(SORRY if self.conv else "Sorry, I couldn't answer that just now.", prio="status")''')
sub(b, r'''    ap.add_argument("--wake-conf", type=float, default=0.5, help="v9.17: confidence needed for the wake phrase")''',
    r'''    ap.add_argument("--wake-conf", type=float, default=0.5, help="v9.17: confidence needed for the wake phrase")
    ap.add_argument("--converse-conf", type=float, default=0.45,
                    help="v9.17: below this mean word confidence Buddy says he did not catch the sentence")''')
print("patched")
