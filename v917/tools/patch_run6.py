#!/usr/bin/env python3
"""v9.17 fix 6: conversation answers are made speakable (no list symbols, whole sentences, one to three sentences
unless the user asked for more) and shorter answers come faster. Run from the v917 folder."""


def sub(p, old, new, n=1):
    s = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
    assert s.count(old) == n, (p, old[:70], s.count(old))
    open(p, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))


b = "src/buddy/buddy.py"
sub(b, r'''def strip_echo(text, alert):''', r'''MORE_RX = _re.compile(r"\b(more|detail|details|detailed|longer|steps?|step by step|recipe|list|everything|"
                      r"explain|how (do|can|to)|tell me about|describe)\b")


def wants_more(question):
    """The user asked for more than a short answer ("explain", "step by step", "tell me more")."""
    return bool(MORE_RX.search((question or "").lower()))


def speakable(raw, long=False):
    """A model reply as something to SAY: list marks and symbols removed, only whole sentences, and at most three
    sentences (six when the user asked for more)."""
    t = _re.sub(r"[*_#`>|]+", " ", raw or "")
    t = _re.sub(r"(?m)^\s*(?:[-•]|\d+[.)])\s+", "", t)                 # "- item", "1. item"
    t = _re.sub(r"\s*\n+\s*", " ", t)
    t = _re.sub(r"\s+", " ", t).strip()
    t = _re.sub(r":\s+(?=[A-Z])", ". ", t)                                  # "ingredients: Rice" -> two sentences
    parts = _re.findall(r"[^.!?]+[.!?]+(?:[\"')\]]+)?|[^.!?]+$", t)
    parts = [p.strip() for p in parts if p.strip()]
    if len(parts) > 1 and not _re.search(r"[.!?][\"')\]]*$", parts[-1]):
        parts = parts[:-1]                                                  # cut off mid-sentence by the length limit
    out = " ".join(parts[:6 if long else 3]).strip()
    return out or (t[:200] if t else "")


def strip_echo(text, alert):''')
sub(b, r'''            raw, dt, retried = ask_model(self.a.llm_url, self.sess, text,
                                         max(self.a.max_tokens, 120) if self.conv else self.a.max_tokens,
                                         self.a.llm_timeout, self.system)''',
    r'''            long = self.conv and wants_more(text)
            raw, dt, retried = ask_model(self.a.llm_url, self.sess, text,
                                         (170 if long else 90) if self.conv else self.a.max_tokens,
                                         self.a.llm_timeout, self.system)
            if self.conv:
                raw = speakable(raw, long)''')
print("patched")
