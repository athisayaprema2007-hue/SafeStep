#!/usr/bin/env python3
"""v9.17 fix 10: (a) timing: the demo names Buddy's sentence "Buddy, <text>" in its 'now speaking' file, so the audio
start was never matched; (b) "Sorry, I didn't catch that" was said every few seconds on background noise - now only
for 2+ words, at most once in 15 s and at most twice in a row; (c) buddy_ctl micoff|micon for timing runs."""


def sub(p, old, new, n=1):
    s = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
    assert s.count(old) == n, (p, old[:70], s.count(old))
    open(p, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))


b = "src/buddy/buddy.py"
sub(b, r'''            if sp.get("speaking") and sp.get("text") == text:
                t = time.monotonic()''', r'''            if sp.get("speaking") and str(sp.get("text") or "").endswith(text):
                t = time.monotonic()''')
sub(b, r'''        log("not understood" + (f" ({why})" if why else "") + ": saying sorry")
        if time.monotonic() - self.t_sorry > 4.0:
            self.t_sorry = time.monotonic()
            self.say(SORRY, prio="status", max_age=8.0)
''', r'''        # 25 Nov 22:09: on background noise this was said every 8 s. Now: at most once in 15 s, and after two in a
        # row Buddy waits quietly until a sentence is understood again.
        n = getattr(self, "sorry_n", 0)
        if time.monotonic() - self.t_sorry > 15.0 and n < 2:
            self.t_sorry, self.sorry_n = time.monotonic(), n + 1
            log("not understood" + (f" ({why})" if why else "") + ": saying sorry")
            self.say(SORRY, prio="status", max_age=8.0)
        else:
            log("not understood" + (f" ({why})" if why else "") + ": quiet (sorry was just said)")
''')
sub(b, r'''        if conf < getattr(self.a, "converse_conf", 0.45) or (intent == "chat" and words < 2 and conf < 0.8):
            self.sorry(f"{words} words, confidence {conf:.2f}")     # an answer being prepared is NOT cancelled
            return
        self.turn += 1
''', r'''        if conf < getattr(self.a, "converse_conf", 0.45) or (intent == "chat" and words < 2 and conf < 0.8):
            if words >= 2:                         # one unclear word is noise, not a question
                self.sorry(f"{words} words, confidence {conf:.2f}")     # a prepared answer is NOT cancelled
            return
        self.turn += 1
        self.sorry_n = 0
''')
sub(b, r'''                    who, wtext = self.speaking_state(time.monotonic())
                    if who == "playing":''', r'''                    if getattr(self, "mic_off", False):           # timing runs: typed questions only
                        continue
                    who, wtext = self.speaking_state(time.monotonic())
                    if who == "playing":''')
sub(b, r'''                elif name in ("fast", "slow"):''', r'''                elif name in ("micoff", "micon"):
                    self.mic_off = name == "micoff"
                    log("microphone " + ("ignored (timing run)" if self.mic_off else "listening again"))
                elif name in ("fast", "slow"):''')
sub("src/buddy/buddy_ctl.py", r'''"ask", "fast", "slow"):''', r'''"ask", "fast", "slow", "micoff", "micon"):''')
t = "tools/latency_bench.py"
sub(t, r'''subprocess.run(ctl + [MODE], check=False)''', r'''subprocess.run(ctl + ["micoff"], check=False)
subprocess.run(ctl + [MODE], check=False)''')
sub(t, r'''print("JSON " + json.dumps(rows))''', r'''subprocess.run(ctl + ["micon"], check=False)
subprocess.run(ctl + ["sleep"], check=False)
print("JSON " + json.dumps(rows))''')
print("patched")
