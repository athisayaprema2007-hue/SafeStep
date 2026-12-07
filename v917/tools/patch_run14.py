def sub(p, old, new, n=1):
    s = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
    assert s.count(old) == n, (p, old[:70], s.count(old))
    open(p, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))
b = "src/buddy/buddy.py"
# timing runs 2-4: one question per run waited 9-21 s for the first token. Each time the background preparation of
# the history was still running and was CANCELLED by the new question; the server then threw the prepared part away
# and read everything again. The preparation is no longer cancelled: the question waits the few seconds it has left.
sub(b, '''        my_turn, tm = self.turn, self.cur_tm if self.cur_tm is not None else {"t_end": time.monotonic()}
        self.cancel_prewarm()
''', '''        my_turn, tm = self.turn, self.cur_tm if self.cur_tm is not None else {"t_end": time.monotonic()}
''')
print("patched")
