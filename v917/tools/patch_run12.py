def sub(p, old, new, n=1):
    s = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
    assert s.count(old) == n, (p, old[:70], s.count(old))
    open(p, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))
b = "src/buddy/buddy.py"
# after a live-tool answer the history changed too: prepare it for the next question (timing run: 8.6 s first token)
sub(b, '''        if intent in ("scene", "find", "guide"):
            tm["tool_ms"] = round((time.monotonic() - t_tool) * 1000)
''', '''        if intent in ("scene", "find", "guide"):
            tm["tool_ms"] = round((time.monotonic() - t_tool) * 1000)
            if getattr(self, "fast", False):
                threading.Thread(target=self.prewarm, args=(self.turn,), daemon=True).start()
''')
sub(b, '''        if my_turn == self.turn:
            self.reply("weather", out, user_text=text, in_history=self.conv)''', '''        if my_turn == self.turn:
            self.reply("weather", out, user_text=text, in_history=self.conv)
            if getattr(self, "fast", False):
                threading.Thread(target=self.prewarm, args=(my_turn,), daemon=True).start()''')
print("patched")
