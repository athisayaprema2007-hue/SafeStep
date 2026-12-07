def sub(p, old, new, n=1):
    s = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
    assert s.count(old) == n, (p, old[:70], s.count(old))
    open(p, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))
b = "src/buddy/buddy.py"
# (1) timing run 3: the first question after a start waited 14.5 s because the model was still loading when Buddy
#     started, so the prompt was never prepared. Now Buddy waits for the model in the background and prepares it.
sub(b, '''        for c_ in CUES + [TOOL_CUE, SORRY, WAKE_REPLY, BYE_REPLY]:
            self.fixed_voice(c_)                   # said at once, never waits for the voice to be rendered
''', '''        for c_ in CUES + [TOOL_CUE, SORRY, WAKE_REPLY, BYE_REPLY]:
            self.fixed_voice(c_)                   # said at once, never waits for the voice to be rendered

        def _ready():
            for _ in range(90):                    # the model server needs up to a minute after a start
                ok_, _why = self._check_llm()
                if ok_:
                    self.llm_ok = True
                    t0_ = time.monotonic()
                    self.prewarm(self.turn)
                    log(f"model ready; conversation prompt prepared in {time.monotonic() - t0_:.1f} s")
                    return
                time.sleep(2.0)
        if getattr(self, "fast", False):
            threading.Thread(target=_ready, daemon=True).start()
''')
# (2) history: 10 turns, cut to 6 (the cut makes the model re-read the history once; rarer is better)
sub(b, '''self.sess = Session(max_turns=9 if self.conv else 4)''', '''self.sess = Session(max_turns=11 if self.conv else 4)''')
sub(b, '''                    if len(self.sess.turns) >= 8:              # trim in a block: the prefix stays reusable
                        for _ in range(len(self.sess.turns) - 4):''', '''                    if len(self.sess.turns) >= 10:             # trim in a block: the prefix stays reusable
                        for _ in range(len(self.sess.turns) - 6):''')
# (3) a long first sentence is started at its first comma, so the voice begins earlier
sub(b, '''                m = SENT_END.search(full, st["done"])
                if not m:
                    break
''', '''                m = SENT_END.search(full, st["done"])
                if not m and not spoken:
                    pend = full[st["done"]:]
                    k = pend.find(", ", 30)
                    if k > 0 and len(_words(pend[:k])) >= 6 and len(_words(pend)) >= len(_words(pend[:k])) + 2:
                        m = __import__("re").compile(r", ").search(full, st["done"] + k)
                if not m:
                    break
''')
print("patched")
