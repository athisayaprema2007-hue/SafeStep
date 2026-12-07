def sub(p, old, new, n=1):
    s = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
    assert s.count(old) == n, (p, old[:70], s.count(old))
    open(p, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))

b = "src/buddy/buddy.py"
sub(b, r'''    t = _re.sub(r"(?m)^\s*(?:[-•]|\d+[.)])\s+", "", t)                 # "- item", "1. item"
    t = _re.sub(r"\s*\n+\s*", " ", t)
    t = _re.sub(r"\s+", " ", t).strip()
    t = _re.sub(r":\s+(?=[A-Z])", ". ", t)                                  # "ingredients: Rice" -> two sentences
''', r'''    t = _re.sub(r"(?m)^\s*(?:[-•]|\d+[.)])\s+(.*?)[.,;:]?\s*$", r"\1;", t)     # "- item" -> "item;"
    t = _re.sub(r"\s*\n+\s*", " ", t)
    t = _re.sub(r"\s+", " ", t).strip()
    t = _re.sub(r":\s+(?=[A-Z])", ": ", t)
    t = _re.sub(r";\s+(?=[A-Z][a-z]+ [a-z]+ [a-z]+ [a-z]+ )", ". ", t)       # a sentence after the list
    t = _re.sub(r";\s*$", ".", t).replace(";", ",")
''')
print("patched")
