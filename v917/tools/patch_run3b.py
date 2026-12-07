def sub(p, old, new, n=1):
    s = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
    assert s.count(old) == n, (p, old[:60], s.count(old))
    open(p, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))

r = "src/buddy/responders.py"
sub(r, '''    for name, pat in ABOUT:
        if re.search(pat, t):
            return name
    return None
''', '''    for name, pat in ABOUT:
        if re.search(pat, t):
            if name == "safestep" and re.search(DETAIL_RX, t):
                return None              # a detail question ("which computer does SafeStep use"): the model knows
            return name
    return None
''')
sub(r, '''ABOUT_TEXT = {''', '''DETAIL_RX = (r"\\b(which|how many|how much|computer|sensors?|camera|speaker|battery|cost|price|who|when|where|why|"
             r"model|jetson|water|microphone|internet|wifi)\\b")
ABOUT_TEXT = {''')
sub(r, '''        if about_topic(t):
            return "about"
''', '''        if about_topic(t):
            return "about"
        if re.search(SAFESTEP_RX, t) and not re.search(r"\\bsafe to\\b|\\bis it safe\\b", t):
            return "chat"                # the project's name is not a safety question
''')
print("patched")
