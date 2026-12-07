#!/usr/bin/env python3
"""Ask the already running local model questions as ONE conversation with the build's conversation prompt (silent,
nothing is spoken). "--new" starts a fresh conversation. usage: llm_ask.py BUILD "question" ..."""
import os
import sys

B = os.path.realpath(sys.argv[1])
sys.path.insert(0, B)
sys.path.insert(0, os.path.join(B, "buddy"))
import buddy as BD            # noqa: E402
import safety                 # noqa: E402
from session import Session   # noqa: E402

sess = Session(max_turns=6)
for q in sys.argv[2:]:
    if q == "--new":
        sess = Session(max_turns=6)
        print("--- new conversation")
        continue
    sess.learn_name(q)
    raw, dt, retried = BD.ask_model("http://127.0.0.1:8081", sess, q, 120, 60.0, safety.SYSTEM_PROMPT_CONVERSE)
    out, info = BD.postprocess(raw, "off")
    sess.note("chat", out, q, True)
    print(f"Q: {q}\nA ({dt:.1f} s{', re-asked' if retried else ''}{'; ' + '; '.join(info) if info else ''}): {out}")
