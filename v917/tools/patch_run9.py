#!/usr/bin/env python3
"""v9.17 fix 9 (owner 25 Nov 22:00: response latency; stopwatch median 8.8 s, max 27 s).
  timing   every conversation turn logs its stages as one "TIMING {...}" line (end of speech, recognition lag, tool,
           model first token / first sentence / total, voice rendering, wait in the speech queue, first audio)
  fast     (conversation mode; "buddy_ctl slow|fast" switches for before/after measurements)
           - the model's reply is streamed and spoken sentence by sentence
           - the conversation prefix is prepared in the background after every answer, and history is trimmed in
             blocks, so a question no longer waits for the whole history to be re-read
           - end of speech after 0.8 s without a new word
           - a short cue ("Let me think." / "Let me check.") when nothing can be said within about 1.2 s
           - no second model call for a repeated answer
  demo     a warning with the same words as one spoken in the last 20 s is not repeated over Buddy's answer
Run from the v917 folder: python tools/patch_run9.py"""


def sub(p, old, new, n=1):
    s = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
    assert s.count(old) == n, (p, old[:70], s.count(old))
    open(p, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))


# ------------------------------------------------------------------------------------------------ detect_demo.py
d = "src/detect_demo.py"
sub(d, r'''        if priority >= PRIO_WARNING and getattr(self, "warnings_off", False):''',
    r'''        if (getattr(self, "buddy_resume", False) and priority == PRIO_WARNING
                and time.monotonic() - getattr(self, "warn_said", {}).get(text, -1e9) < 20.0):
            # v9.17 (owner 25 Nov 22:00): Buddy's answer must not wait behind REPEATED warnings. The same words
            # were spoken less than 20 s ago and Buddy is answering: not said again now (urgent ones always are).
            cur = getattr(self, "current_item", None)
            busy = (self.current_prio is not None and self.current_prio <= PRIO_STATUS and cur is not None
                    and cur[7] is not None) or any(it[0] <= PRIO_STATUS and it[7] is not None for it in self.items)
            if busy:
                self.log.append(("repeat_skipped", text))
                print(f"{ts()} repeated warning not spoken while Buddy answers (said {time.monotonic() - self.warn_said[text]:.0f} s ago): {text}",
                      flush=True)
                self._notify(on_result, "dropped:muted")
                return
        if priority >= PRIO_WARNING and getattr(self, "warnings_off", False):''')
sub(d, r'''            self.log.append(("say", text))
            self._result(seq_id, "started", final=False)''', r'''            self.log.append(("say", text))
            if priority >= PRIO_WARNING:
                ws_ = getattr(self, "warn_said", {})
                ws_[text] = time.monotonic()
                self.warn_said = dict(list(ws_.items())[-30:])
            self._result(seq_id, "started", final=False)''')

# ------------------------------------------------------------------------------------------------------- buddy.py
b = "src/buddy/buddy.py"
sub(b, r'''def _norm(s):''', r'''def _llm_stream(url, msgs, max_tokens, timeout, on_text):
    """The reply as it is written. on_text(text so far) is called for every piece and returns True to stop
    (the connection is closed, which stops the model). -> (text, s to the first piece or None, total s)."""
    body = json.dumps({"messages": msgs, "max_tokens": max_tokens, "temperature": 0.5, "cache_prompt": True,
                       "stream": True}).encode()
    req = urllib.request.Request(url + "/v1/chat/completions", data=body, headers={"Content-Type": "application/json"})
    t0, ttft, full = time.monotonic(), None, ""
    with urllib.request.urlopen(req, timeout=timeout) as r:
        for line in r:
            line = line.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            dta = line[5:].strip()
            if dta == "[DONE]":
                break
            try:
                piece = (json.loads(dta)["choices"][0].get("delta") or {}).get("content") or ""
            except (ValueError, KeyError, IndexError):
                continue
            if not piece:
                continue
            if ttft is None:
                ttft = time.monotonic() - t0
            full += piece
            if on_text(full):
                break
    return full, ttft, time.monotonic() - t0


SENT_END = __import__("re").compile(r"[.!?][\"')\]]*\s+|\n+")
CUES = ["Let me think.", "One moment.", "Okay, let me see."]
TOOL_CUE = "Let me check."


def _norm(s):''')
sub(b, r'''        self.sess = Session(max_turns=6 if self.conv else 4)     # this conversation only, RAM only''',
    r'''        self.sess = Session(max_turns=9 if self.conv else 4)     # this conversation only, RAM only
        self.fast = self.conv and not getattr(a, "slow", False)  # v9.17 latency work; buddy_ctl slow|fast
        self.cur_tm, self.cue_i, self.fixed, self.prewarm_conn = None, 0, {}, None''')
sub(b, r'''    def say(self, text, prio="chat", max_age=20.0, private=False):
        """private = conversation content: logged (here and by the demo) only as a word count unless --log-text."""
        if self.lead_in and not text.lower().startswith(self.lead_in.lower().rstrip(",")):
            text = f"{self.lead_in} {text}"
        t0 = time.monotonic()
        wav = self.render(text)
''', r'''    def fixed_voice(self, text):
        """A short phrase rendered once into its own file, so it can be said at once (cues, 'Yes, I'm listening')."""
        if text in self.fixed and os.path.isfile(self.fixed[text]):
            return self.fixed[text]
        wav = self.render(text)
        if not wav:
            return None
        try:
            import hashlib
            import shutil
            path = os.path.join(self.tts_dir, "fixed_" + hashlib.md5(text.encode()).hexdigest()[:10] + ".wav")
            shutil.copyfile(wav, path)
            self.fixed[text] = path
            return path
        except OSError:
            return wav

    def _watch_audio(self, tm, kind, text, t_sent):
        """Timing: when does the loudspeaker actually start this sentence (the demo's 'now speaking' file)?"""
        end = time.monotonic() + 40.0
        while time.monotonic() < end:
            try:
                with open(self.a.speaking_file) as f:
                    sp = json.load(f)
            except (OSError, ValueError):
                sp = {}
            if sp.get("speaking") and sp.get("text") == text:
                t = time.monotonic()
                tm[kind + "_audio_ms"] = round((t - tm["t_end"]) * 1000)
                tm[kind + "_queue_ms"] = round((t - t_sent) * 1000)
                break
            time.sleep(0.03)
        if kind == "ans":
            tm["first_audio_ms"] = min(v for v in (tm.get("cue_audio_ms"), tm.get("ans_audio_ms"), 9e9) if v is not None)
            if tm["first_audio_ms"] >= 9e9:
                tm["first_audio_ms"] = None
            log("TIMING " + json.dumps({k: v for k, v in tm.items() if k != "t_end"}))

    def say(self, text, prio="chat", max_age=20.0, private=False):
        """private = conversation content: logged (here and by the demo) only as a word count unless --log-text."""
        if self.lead_in and not text.lower().startswith(self.lead_in.lower().rstrip(",")):
            text = f"{self.lead_in} {text}"
        t0 = time.monotonic()
        wav = self.fixed.get(text) if (text in self.fixed and os.path.isfile(self.fixed[text])) else self.render(text)
        tm = self.cur_tm
        if tm is not None and self.a.speaking_file and text != SORRY:
            kind = "cue" if text in CUES or text == TOOL_CUE else "ans"
            if kind + "_sent" not in tm:
                tm[kind + "_sent"] = True
                tm[kind + "_tts_ms"] = round((time.monotonic() - t0) * 1000)
                tm[kind + "_ready_ms"] = round((time.monotonic() - tm["t_end"]) * 1000)
                threading.Thread(target=self._watch_audio, args=(tm, kind, text, time.monotonic()),
                                 daemon=True).start()
''')
sub(b, r'''    def weather(self, text):
        import weather as W
        my_turn = self.turn
        t0 = time.monotonic()
        out, city = W.answer(text, self.last_city)
''', r'''    def cue(self, my_turn, text=None):
        """Something to say at once when the real answer needs longer (owner 25 Nov 22:00)."""
        if my_turn != self.turn:
            return
        if text is None:
            self.cue_i += 1
            text = CUES[self.cue_i % len(CUES)]
        self.say(text, prio="chat", max_age=6.0)

    def weather(self, text):
        import weather as W
        my_turn = self.turn
        t0 = time.monotonic()
        tmr = None
        if self.fast:
            tmr = threading.Timer(1.2, self.cue, args=(my_turn, TOOL_CUE))
            tmr.daemon = True
            tmr.start()
        out, city = W.answer(text, self.last_city)
        if tmr is not None:
            tmr.cancel()
        if self.cur_tm is not None:
            self.cur_tm["tool_ms"] = round((time.monotonic() - t0) * 1000)
''')
sub(b, r'''    def on_sentence(self, text, conf):
        was = self.awake''', r'''    def on_sentence(self, text, conf, tm=None):
        was = self.awake''')
sub(b, r'''            self.sorry(f"{words} words, confidence {conf:.2f}")     # an answer being prepared is NOT cancelled
            return
        self.turn += 1
''', r'''            self.sorry(f"{words} words, confidence {conf:.2f}")     # an answer being prepared is NOT cancelled
            return
        self.turn += 1
        tm = dict(tm or {})
        tm.setdefault("t_end", time.monotonic())
        tm.update(turn=self.turn, intent=intent, words=words, mode="fast" if self.fast else "slow",
                  context_turns=len(self.sess.turns))
        self.cur_tm = tm
        t_tool = time.monotonic()
''')
sub(b, r'''        log(f"heard {len(q.split())} words (confidence {conf:.2f}) -> intent {intent}"
            + (f": {q!r}" if self.a.log_text else ""))
        self.handle_intent(intent, q)
''', r'''        log(f"heard {len(q.split())} words (confidence {conf:.2f}) -> intent {intent}"
            + (f": {q!r}" if self.a.log_text else ""))
        self.handle_intent(intent, q)
        if intent in ("scene", "find", "guide"):
            tm["tool_ms"] = round((time.monotonic() - t_tool) * 1000)
''')
sub(b, r'''                was_awake = self.awake
                alert_text, alert_t = "", -1e9
                while True:
                    b = p.stdout.read(3200)''', r'''                was_awake = self.awake
                alert_text, alert_t = "", -1e9
                t_stream0, nread, last_partial, t_partial = time.monotonic(), 0, "", time.monotonic()
                while True:
                    b = p.stdout.read(3200)
                    nread += len(b)''')
sub(b, r'''                    rec = wake if (not self.awake and wake is not None) else free
                    if rec.AcceptWaveform(b):
                        res = json.loads(rec.Result())
''', r'''                    rec = wake if (not self.awake and wake is not None) else free
                    res, forced = None, False
                    if rec.AcceptWaveform(b):
                        res = json.loads(rec.Result())
                    elif rec is free:
                        # the words so far: when they stop changing, the user has stopped speaking. Fast mode
                        # ends the sentence after --end-silence instead of waiting for the recogniser's own rule.
                        pt = json.loads(rec.PartialResult()).get("partial", "")
                        if pt != last_partial:
                            last_partial, t_partial = pt, time.monotonic()
                        elif pt and self.fast and who != "playing" \
                                and time.monotonic() - t_partial >= getattr(self.a, "end_silence", 0.8):
                            res, forced = json.loads(rec.FinalResult()), True
                    if res is not None:
                        now_ = time.monotonic()
                        tm = {"t_end": t_partial if last_partial else now_,
                              "eos_ms": round((now_ - t_partial) * 1000) if last_partial else None,
                              "stt_lag_ms": round((now_ - (t_stream0 + nread / 32000.0)) * 1000),
                              "eos_by": "0.8 s rule" if forced else "recogniser"}
                        last_partial, t_partial = "", now_
''')
sub(b, r'''                            text = {"stop": "stop", "sleep": "bye", "wake": "hey buddy"}[cmd]
                        elif since < 3.0 and is_echo(text, alert_text):
                            log(f"ignored {len(text.split())} heard words: they match what was just played")
                            continue
                        self.on_sentence(text, conf)''', r'''                            text = {"stop": "stop", "sleep": "bye", "wake": "hey buddy"}[cmd]
                        elif since < 3.0 and is_echo(text, alert_text):
                            log(f"ignored {len(text.split())} heard words: they match what was just played")
                            continue
                        self.on_sentence(text, conf, tm)''')
sub(b, r'''        my_turn = self.turn
        if self.conv:                              # the newest question is answered; an older one gives way''',
    r'''        if self.fast:
            return self.converse_fast(text)
        my_turn = self.turn
        if self.conv:                              # the newest question is answered; an older one gives way''')
sub(b, r'''            if self.conv:
                raw = speakable(raw, long)''', r'''            if self.conv:
                raw = speakable(raw, long)
                while len(self.sess.turns) > 6:    # "slow" (before) mode: 6 turns, the oldest leaves every turn
                    self.sess.turns.popleft()
            if self.cur_tm is not None:
                self.cur_tm["llm_total_ms"] = round(dt * 1000)''')
sub(b, r'''    # --- push-to-talk ------------------------------------------------------------------------------------
    def reply_still_wanted(self, my_turn):''', r'''    def cancel_prewarm(self):
        c, self.prewarm_conn = self.prewarm_conn, None
        if c is not None:
            try:
                c.sock.shutdown(socket.SHUT_RDWR)
            except Exception:  # noqa: BLE001
                pass
            try:
                c.close()
            except Exception:  # noqa: BLE001
                pass

    def prewarm(self, my_turn):
        """After an answer: let the model read the conversation so far NOW (while Buddy speaks and the user
        thinks), so the next question only has to read the question. Cancelled when the next question arrives."""
        import http.client
        import urllib.parse
        try:
            u = urllib.parse.urlparse(self.a.llm_url)
            msgs = self.sess.messages(self.system, ".", extra_system=safety.clock_note())
            c = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=60)
            self.prewarm_conn = c
            t0 = time.monotonic()
            c.request("POST", "/v1/chat/completions",
                      body=json.dumps({"messages": msgs, "max_tokens": 1, "cache_prompt": True}),
                      headers={"Content-Type": "application/json"})
            c.getresponse().read()
            if my_turn == self.turn:
                log(f"conversation so far prepared for the next question in {time.monotonic() - t0:.1f} s")
        except Exception:  # noqa: BLE001      cancelled by the next question, or the server is busy: harmless
            pass
        finally:
            if self.prewarm_conn is not None and my_turn == self.turn:
                self.prewarm_conn = None

    def converse_fast(self, text):
        """v9.17 latency: the reply is streamed and each sentence is spoken as soon as it is complete."""
        my_turn, tm = self.turn, self.cur_tm if self.cur_tm is not None else {"t_end": time.monotonic()}
        self.cancel_prewarm()
        if not self.busy.acquire(timeout=25.0):
            self.sorry("still busy with the previous question")
            return
        if my_turn != self.turn:
            self.busy.release()
            return
        long = wants_more(text)
        limit = 6 if long else 3
        spoken, st = [], {"done": 0, "removed": 0, "t_first": None}
        tmr = threading.Timer(1.2, self.cue, args=(my_turn,))
        tmr.daemon = True
        tmr.start()

        def speak(piece):
            s_ = speakable(piece, True)
            if not s_ or len(_words(s_)) < 2 and not spoken:
                return
            s_, removed = safety.walking_guard(s_)
            st["removed"] += len(removed) if hasattr(removed, "__len__") else int(bool(removed))
            if not s_ or my_turn != self.turn:
                return
            tmr.cancel()
            if st["t_first"] is None:
                st["t_first"] = time.monotonic()
            spoken.append(s_)
            self.say(s_, prio="chat", max_age=45.0, private=True)

        def on_text(full):
            while len(spoken) < limit:
                m = SENT_END.search(full, st["done"])
                if not m:
                    break
                piece, st["done"] = full[st["done"]:m.end()], m.end()
                if len(_words(piece)) >= 2:
                    speak(piece)
            return len(spoken) >= limit or my_turn != self.turn

        t_req = time.monotonic()
        try:
            msgs = self.sess.messages(self.system, text, extra_system=safety.clock_note())
            full, ttft, total = _llm_stream(self.a.llm_url, msgs, 170 if long else 90, self.a.llm_timeout, on_text)
            tail = full[st["done"]:].strip()
            if tail and len(spoken) < limit and my_turn == self.turn and (not spoken or tail[-1:] in ".!?\"')"):
                speak(tail)                        # the last sentence (the stream ended without a space after it)
            tmr.cancel()
            tm.update(llm_wait_ms=round((t_req - tm["t_end"]) * 1000),
                      llm_first_token_ms=None if ttft is None else round(ttft * 1000),
                      llm_first_sentence_ms=None if st["t_first"] is None else round((st["t_first"] - t_req) * 1000),
                      llm_total_ms=round(total * 1000), sentences=len(spoken))
            log(f"conversation: streamed, first words after {ttft if ttft is not None else -1:.1f} s, "
                f"{len(spoken)} sentence(s) in {total:.1f} s, context {len(self.sess.turns)} turn(s)"
                + (f"; walking guard removed {st['removed']}" if st["removed"] else "")
                + (f"; raw: {full[:160]!r}" if self.a.log_text else ""))
            log("TIMING_LLM " + json.dumps({k: tm.get(k) for k in ("turn", "llm_wait_ms", "llm_first_token_ms",
                                                                    "llm_first_sentence_ms", "llm_total_ms",
                                                                    "sentences")}))
            if my_turn == self.turn:
                if spoken:
                    self.sess.note("chat", " ".join(spoken), text, True)
                    if len(self.sess.turns) >= 8:              # trim in a block: the prefix stays reusable
                        for _ in range(len(self.sess.turns) - 4):
                            self.sess.turns.popleft()
                else:
                    self.say(SORRY, prio="status", max_age=8.0)
        except Exception as e:  # noqa: BLE001
            tmr.cancel()
            log(f"conversation failed: {e.__class__.__name__}: {e}")
            if my_turn == self.turn and not spoken:
                self.say(SORRY, prio="status", max_age=8.0)
        finally:
            self.busy.release()
        if my_turn == self.turn:
            threading.Thread(target=self.prewarm, args=(my_turn,), daemon=True).start()

    # --- push-to-talk ------------------------------------------------------------------------------------
    def reply_still_wanted(self, my_turn):''')
sub(b, r'''                elif name in ("wake", "sleep"):                   # v9.17: buddy_ctl.py wake|sleep''',
    r'''                elif name == "ask" and ev.get("text"):            # v9.17 timing runs: a question as if heard
                    self.awake = True
                    self.on_sentence(str(ev["text"]).lower()[:300], 1.0,
                                     {"t_end": time.monotonic(), "eos_ms": None, "stt_lag_ms": None,
                                      "eos_by": "typed"})
                elif name in ("fast", "slow"):
                    self.fast = self.conv and name == "fast"
                    self.cancel_prewarm()
                    self.sess.forget()
                    log(f"latency mode: {name} (conversation forgotten so both modes start equal)")
                elif name in ("wake", "sleep"):                   # v9.17: buddy_ctl.py wake|sleep''')
sub(b, r'''    ap.add_argument("--converse-conf", type=float, default=0.45,''',
    r'''    ap.add_argument("--end-silence", type=float, default=0.8,
                    help="v9.17: s without a new word after which a sentence is taken as finished (fast mode)")
    ap.add_argument("--slow", action="store_true", help="v9.17: conversation mode without the latency changes")
    ap.add_argument("--converse-conf", type=float, default=0.45,''')
sub(b, r'''        log("CONVERSE mode: the microphone is open all the time (owner's request); asleep until 'hey buddy'; "''',
    r'''        for c_ in CUES + [TOOL_CUE, SORRY, WAKE_REPLY, BYE_REPLY]:
            self.fixed_voice(c_)                   # said at once, never waits for the voice to be rendered
        log("CONVERSE mode: the microphone is open all the time (owner's request); asleep until 'hey buddy'; "''')

c = "src/buddy/buddy_ctl.py"
sub(c, r'''"delete-recordings", "chat", "say", "wake", "sleep"):''',
    r'''"delete-recordings", "chat", "say", "wake", "sleep", "ask", "fast", "slow"):''')
sub(c, r'''if sys.argv[1] in ("chat", "say"):''', r'''if sys.argv[1] in ("chat", "say", "ask"):''')
print("patched")
