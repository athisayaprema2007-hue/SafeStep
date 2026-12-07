"""v9.17: conversation mode for buddy/buddy.py (hey buddy / bye, continuous listening, weather, find, guide).
Usage: patch_buddy.py FILE"""
import ast
import sys

p = sys.argv[1]
s = open(p, encoding="utf-8", newline="").read()
if "--converse" in s:
    sys.exit("already patched")


def rep(a, b, n=1):
    global s
    assert s.count(a) == n, (a[:60], s.count(a))
    s = s.replace(a, b)


rep('''def route(text, sess):
    """Intent for a transcript, using the session for scene follow-ups. Also notes a name the user tells."""
    sess.learn_name(text)
    return R.classify(text, sess.last_intent, sess.since_intent())
''', r'''def route(text, sess, extra=()):
    """Intent for a transcript, using the session for scene follow-ups. Also notes a name the user tells.
    v9.17: `extra` switches on the weather / find / guide intents (empty = routing exactly as before)."""
    sess.learn_name(text)
    if extra:
        return R.classify(text, sess.last_intent, sess.since_intent(), extra)
    return R.classify(text, sess.last_intent, sess.since_intent())


# --- v9.17 conversation mode (--converse, OFF by default; owner 2026-11-25) --------------------------------------
# The microphone stays open. Asleep, Buddy reacts only to "hey buddy"; awake, every sentence is a question for him
# until the user says "bye". Recognition is the same offline Vosk model; nothing is recorded or saved.
_re = __import__("re")
WAKE_RX = _re.compile(r"\b(hey|hi|hello|hay|hey there|okay|ok|a|the)\s+(buddy|body|bodie|buddie|birdie|buddies)\b|"
                      r"^(buddy|body)\b")
BYE_RX = _re.compile(r"\b(bye|goodbye|good bye|bye bye|see you( later)?|good night|go to sleep|stop listening|"
                     r"that'?s all|that is all)\b|^(ok(ay)? )?(by|buy)( by| bye| buy)?( buddy| body)?$")
WAKE_GRAMMAR = ["hey buddy", "hi buddy", "hello buddy", "okay buddy", "[unk]"]
WAKE_REPLY = "Yes, I'm listening."
BYE_REPLY = "Goodbye. Say hey Buddy when you need me."


def wake_split(text):
    """(woke, rest): 'hey buddy what is ahead' -> (True, 'what is ahead'); no wake phrase -> (False, text)."""
    m = WAKE_RX.search(text or "")
    if not m:
        return False, (text or "").strip()
    return True, (text[m.end():]).strip()


def converse_step(awake, text, conf=1.0, min_conf=0.5):
    """One recognised sentence -> (awake_after, action, question). Pure, so it can be tested without a microphone.
    action: 'ignore' | 'wake' | 'sleep' | 'ask'. Asleep, only the wake phrase does anything."""
    text = (text or "").strip().lower()
    if not text:
        return awake, "ignore", ""
    woke, rest = wake_split(text)
    if not awake:
        if woke and conf >= min_conf:
            return True, ("ask" if len(rest.split()) >= 2 and not BYE_RX.search(rest) else "wake"), rest
        return False, "ignore", ""
    if BYE_RX.search(text):
        return False, "sleep", ""
    if woke:
        return True, ("ask" if rest else "wake"), rest
    return True, "ask", text
''')

rep('''        self.sess = Session(max_turns=4)             # this conversation only, RAM only (4: replay latency)
''', '''        self.sess = Session(max_turns=4)             # this conversation only, RAM only (4: replay latency)
        self.awake = bool(getattr(a, "start_awake", False))      # v9.17 --converse: asleep until "hey buddy"
        self.extra = tuple(x for x, on in (("weather", getattr(a, "converse", False)),
                                           ("find", getattr(a, "converse", False)),
                                           ("guide", getattr(a, "guide", False))) if on)
        self.last_city = None
''')

rep('''        elif intent == "safety":
            self.reply(intent, safety.REFUSAL + " You can ask me what the camera sees.")
''', '''        elif intent == "safety":
            self.reply(intent, safety.REFUSAL + " You can ask me what the camera sees.")
        elif intent == "find":                     # v9.17: "do you see a chair?" from the camera state
            word, label = R.asked_object(text)
            self.reply(intent, R.find_answer(st, now, word, label))
        elif intent == "guide":                    # v9.17: the demo's own side choice (only with --guide)
            self.reply(intent, R.guide_answer(st, now))
        elif intent == "weather":                  # v9.17: free online service; says so when there is no internet
            threading.Thread(target=self.weather, args=(text,), daemon=True).start()
''')

rep('''    def delete_recordings(self):''', '''    def weather(self, text):
        import weather as W
        my_turn = self.turn
        t0 = time.monotonic()
        out, city = W.answer(text, self.last_city)
        if city:
            self.last_city = city
        log(f"weather: answered in {time.monotonic() - t0:.1f} s"
            + (" (no internet)" if out == W.NO_NET else " (no city)" if out == W.NO_CITY else ""))
        if my_turn == self.turn:
            self.reply("weather", out)

    # --- v9.17 conversation mode -------------------------------------------------------------------------
    def speaking_now(self, now):
        """SafeStep (a warning or Buddy himself) is playing, or stopped less than echo_tail ago: the webcam
        microphone hears the loudspeaker, so that audio must not be taken for the user."""
        if not self.a.speaking_file:
            return False
        try:
            with open(self.a.speaking_file) as f:
                sp = json.load(f)
        except (OSError, ValueError):
            return False
        return bool(sp.get("speaking")) or now - float(sp.get("t_mono", -1e9)) < self.a.echo_tail

    def on_sentence(self, text, conf):
        was = self.awake
        self.awake, action, q = converse_step(self.awake, text, conf, self.a.wake_conf)
        if action == "ignore":
            return
        shown = f": {text!r}" if self.a.log_text else ""
        log(f"CONVERSE {'awake' if was else 'asleep'} -> {'awake' if self.awake else 'asleep'} ({action}, "
            f"{len(text.split())} words, confidence {conf:.2f}){shown}")
        if action == "sleep":
            self.turn += 1                         # an answer still being prepared is dropped
            self.stop_chat()
            self.say(BYE_REPLY, prio="status", max_age=6.0)
            return
        if action == "wake":
            self.turn += 1
            self.sess.touch()
            self.say(WAKE_REPLY, prio="status", max_age=4.0)
            return
        self.turn += 1
        if self.sess.touch():
            log("conversation context expired after 10 minutes without talking")
        intent = route(q, self.sess, self.extra)
        if intent == "chat" and (len(q.split()) < 2 or conf < self.a.min_conf):
            if len(q.split()) >= 3:                # a real sentence that was not understood: say so once
                self.say("Sorry, I didn't catch that.", prio="status", max_age=4.0)
            log(f"not sent to the model ({len(q.split())} words, confidence {conf:.2f})")
            return
        log(f"heard {len(q.split())} words (confidence {conf:.2f}) -> intent {intent}"
            + (f": {q!r}" if self.a.log_text else ""))
        self.handle_intent(intent, q)

    def converse_loop(self):
        """Continuous listening. One parec stream; while asleep a small wake-phrase grammar is used (much less
        likely to mistake other speech for the wake phrase), awake the full model. Restarts itself on any error."""
        import vosk
        log("CONVERSE mode: the microphone is open all the time (owner's request); asleep until 'hey buddy'; "
            "words are " + ("LOGGED (--log-text)" if self.a.log_text else "not logged") + ", nothing is saved")
        while True:
            p = None
            try:
                cmd = ["parec", "--format=s16le", "--rate=16000", "--channels=1", "--latency-msec=50"]
                if self.a.mic:
                    cmd.append(f"--device={self.a.mic}")
                p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                free = vosk.KaldiRecognizer(self.vosk_model, 16000)
                free.SetWords(True)
                try:
                    wake = vosk.KaldiRecognizer(self.vosk_model, 16000, json.dumps(WAKE_GRAMMAR))
                    wake.SetWords(True)
                except Exception as e:  # noqa: BLE001
                    wake = None
                    log(f"wake-phrase grammar not available ({e.__class__.__name__}); using the full model asleep")
                was_awake = self.awake
                while True:
                    b = p.stdout.read(3200)
                    if not b:
                        raise OSError("microphone stream ended")
                    if self.recording.is_set():      # a push-to-talk recording owns the microphone words
                        continue
                    if self.awake != was_awake:      # state changed: start both recognisers clean
                        free.Reset()
                        if wake is not None:
                            wake.Reset()
                        was_awake = self.awake
                    if self.speaking_now(time.monotonic()):
                        b = bytes(len(b))
                    rec = wake if (not self.awake and wake is not None) else free
                    if rec.AcceptWaveform(b):
                        res = json.loads(rec.Result())
                        text = " ".join(res.get("text", "").replace("[unk]", " ").split())
                        if self.awake:
                            text = R.clean_transcript(text) if not WAKE_RX.search(text) else text
                        if not text:
                            continue
                        ws = [w.get("conf", 0.0) for w in res.get("result", []) if w.get("word") != "[unk]"]
                        self.on_sentence(text, sum(ws) / len(ws) if ws else 0.0)
            except Exception as e:  # noqa: BLE001
                log(f"CONVERSE listening stopped ({e.__class__.__name__}: {e}); restarting in 3 s")
                time.sleep(3)
            finally:
                if p is not None:
                    try:
                        p.terminate()
                    except OSError:
                        pass

    def delete_recordings(self):''')

rep('''    def ptt(self):
        if self.recording.is_set():               # second press = stop listening now
            self.stop_rec.set()
            return
''', '''    def ptt(self):
        if getattr(self.a, "converse", False) and self.vosk_model is not None:
            self.awake = True                      # v9.17: in conversation mode the key simply wakes Buddy
            self.turn += 1
            self.sess.touch()
            self.say(WAKE_REPLY, prio="status", max_age=4.0)
            return
        if self.recording.is_set():               # second press = stop listening now
            self.stop_rec.set()
            return
''')

rep('''            intent = route(text, self.sess)
            if intent == "chat" and (len(text.split()) < 3''', '''            intent = route(text, self.sess, self.extra)
            if intent == "chat" and (len(text.split()) < 3''')
rep('''                    self.handle_intent(route(ev["text"], self.sess), ev["text"])''',
    '''                    self.handle_intent(route(ev["text"], self.sess, self.extra), ev["text"])''')
rep('''                elif name == "say" and ev.get("text"):''', '''                elif name in ("wake", "sleep"):                   # v9.17: buddy_ctl.py wake|sleep
                    self.on_sentence("hey buddy" if name == "wake" else "bye", 1.0)
                elif name == "say" and ev.get("text"):''')
rep('''    a = ap.parse_args()
    b = Buddy(a)
    threading.Thread(target=b.warm_up, daemon=True).start()
''', '''    ap.add_argument("--converse", action="store_true",
                    help="v9.17: listen continuously; 'hey buddy' wakes Buddy, 'bye' sends him to sleep. OFF by "
                         "default (push-to-talk only)")
    ap.add_argument("--start-awake", action="store_true", help="v9.17: with --converse, start awake")
    ap.add_argument("--wake-conf", type=float, default=0.5, help="v9.17: confidence needed for the wake phrase")
    ap.add_argument("--guide", action="store_true",
                    help="v9.17: answer 'can you guide me' from the demo's side choice (the demo needs --guide too)")
    a = ap.parse_args()
    b = Buddy(a)
    threading.Thread(target=b.warm_up, daemon=True).start()
    if a.converse and b.vosk_model is not None:
        threading.Thread(target=b.converse_loop, daemon=True).start()
    elif a.converse:
        log("CONVERSE mode not started: speech recognition is OFF (" + b.stt_why + ")")
''')
ast.parse(s)
open(p, "w", encoding="utf-8", newline="").write(s)
print("buddy patched")
