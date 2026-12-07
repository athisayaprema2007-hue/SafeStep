def sub(p, old, new, n=1):
    s = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
    assert s.count(old) == n, (p, old[:70], s.count(old))
    open(p, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))

t = "src/tests/test_v917.py"
sub(t, '''      and [l for l in c if l.startswith("COMPONENT demo:")] == [l for l in base if l.startswith("COMPONENT demo:")], c)''',
'''      # 25 Nov evening (owner: warnings interrupt Buddy, Buddy resumes; longer history): with --converse the demo
      # also gets --buddy-resume and the model a 2048 context. Expectation changed from "demo line identical".
      and [l.replace(" --buddy-resume", "") for l in c if l.startswith("COMPONENT demo:")]
      == [l for l in base if l.startswith("COMPONENT demo:")]
      and any(l.startswith("COMPONENT demo:") and "--buddy-resume" in l for l in c)
      and any(l.startswith("COMPONENT llm:") and " -c 2048 " in l for l in c)
      and not any("--buddy-resume" in l or " -c 2048 " in l for l in base), c)''')
sub(t, '''b.sess, b.awake, b.extra, b.turn, b.last_city = Session(max_turns=4), False, X, 0, None''',
'''b.sess, b.awake, b.extra, b.turn, b.last_city = Session(max_turns=6), False, X, 0, None
b.conv, b.t_sorry, b.system = True, -1e9, "x"''')
sub(t, '''check("B12 awake: a stray word is ignored silently; an unclear sentence gets one 'didn't catch that', never the model",
      said[n:] == ["Sorry, I didn't catch that."] and asked == ["tell me a joke please"], said[n:])''',
'''# 25 Nov evening (owner: "never stay silent"): expectation changed. Before: a stray word was ignored silently and the
# apology was "Sorry, I didn't catch that."  Now: anything not understood gets the apology below (once in 4 s).
check("B12 awake: what is not understood is never silent - one 'Sorry, I didn't catch that. Can you repeat?', "
      "and it never reaches the model",
      said[n:] == [BD.SORRY] and BD.SORRY == "Sorry, I didn't catch that. Can you repeat?"
      and asked == ["tell me a joke please"], said[n:])
n, k = len(said), len(asked)
OFF = ["introduce yourself", "what is safe step", "is it safe to cross the road", "can you explain it",
       "what is the status of my order", "how do i make tea", "say that again", "what is my name"]
for line in OFF:
    b.on_sentence(line, 0.9)
check("B12b conversation mode: off-script questions all go to the model - no fixed answer, no safety-word reply",
      asked[k:] == OFF and said[n:] == [], (asked[k:], said[n:]))
check("B12c a warning's own words are removed from what the open microphone heard",
      BD.strip_echo("obstacle on your left please pause", "Obstacle on your left. Please pause.") == ""
      and BD.strip_echo("what is the capital obstacle on your left please pause of france",
                        "Obstacle on your left. Please pause.") == "what is the capital of france"
      and BD.strip_echo("tell me about the moon landing", "Obstacle ahead. Please pause.")
      == "tell me about the moon landing")''')
print("patched")
