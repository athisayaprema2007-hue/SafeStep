#!/usr/bin/env python3
"""v9.17 fix 8 (owner 25 Nov 21:45: Buddy reacts to its own voice / SafeStep's speech and to noise).
  buddy.py        while anything is being played, heard audio is ignored EXCEPT the commands stop / bye / hey buddy,
                  and those only when the played sentence does not contain them; for 2 s afterwards a heard sentence
                  that matches what was just played is dropped; bye / stop need confidence 0.6; 'boy' is no goodbye
  detect_demo.py  the 'now speaking' file carries the text of everything played; the 60 s 'not fully working'
                  reminder is silent in Buddy test mode
Run from the v917 folder: python tools/patch_run8.py"""


def sub(p, old, new, n=1):
    s = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
    assert s.count(old) == n, (p, old[:70], s.count(old))
    open(p, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))


d = "src/detect_demo.py"
sub(d, r'''                                                   "text": text if priority >= PRIO_WARNING else ""})''',
    r'''                                                   "text": spoken})''', 2)
sub(d, r'''        if priority >= PRIO_WARNING and getattr(self, "warnings_off", False):''',
    r'''        if getattr(self, "warnings_off", False) and priority == PRIO_STATUS and audio_file is None \
                and "not fully working" in text:
            self._notify(on_result, "dropped:muted")     # Buddy test mode: the 60 s reminder stays in the log only
            return
        if priority >= PRIO_WARNING and getattr(self, "warnings_off", False):''')

b = "src/buddy/buddy.py"
sub(b, r'''^(ok(ay)? |oh )?(by|buy|boy)( by| bye| buy)?( buddy| body| boy)?$")''',
    r'''^(ok(ay)? )?(by|buy)( by| bye| buy)?( buddy| body)?$")''')
sub(b, r'''    if BYE_RX.search(text):
        return False, "sleep", ""
''', r'''    if BYE_RX.search(text):
        # 25 Nov 21:37: one word at confidence 0.15 (room noise) sent Buddy to sleep. A goodbye must be clear.
        return (False, "sleep", "") if conf >= 0.6 else (True, "ignore", "")
''')
sub(b, r'''def strip_echo(text, alert):''', r'''def _words(s_):
    return "".join(c if c.isalnum() or c == " " else " " for c in (s_ or "").lower()).split()


def is_echo(heard, played):
    """The heard sentence is (mostly) what the loudspeaker just said: at least 60 % of its words are in it."""
    h, p_ = _words(heard), set(_words(played))
    if not h or not p_:
        return False
    return sum(w in p_ for w in h) / len(h) >= 0.6


def barge_in(heard, played, conf):
    """While something is being PLAYED only a command from the user counts: 'stop' / 'bye' / 'hey buddy', heard
    clearly, and only when the played sentence does not itself contain that word (then it is the loudspeaker).
    -> 'stop' | 'sleep' | 'wake' | None."""
    h, p_ = " ".join(_words(heard)), set(_words(played))
    if not h or conf < 0.6:
        return None
    if _re.fullmatch(r"(please )?(stop|quiet|be quiet|stop talking|enough)( buddy| please)?", h) \
            and not p_ & {"stop", "quiet", "enough"}:
        return "stop"
    if BYE_RX.search(h) and len(h.split()) <= 3 and not p_ & {"bye", "goodbye", "by", "buy", "night"}:
        return "sleep"
    if _re.fullmatch(r"(hey|hi|hello|okay) buddy", h) and "buddy" not in p_:
        return "wake"
    return None


def strip_echo(text, alert):''')
sub(b, r'''        if int(sp.get("prio", 0)) >= 2:
            return "alert", str(sp.get("text") or "obstacle ahead please pause on your left right very close sensor")
        return "buddy", ""
''', r'''        # 25 Nov 21:45 (owner): nothing that is being played may be taken for the user - Buddy's voice, a status
        # line or a warning alike. ('alert' kept the microphone open for an hour; warning words leaked through.)
        return "playing", str(sp.get("text") or "")
''')
sub(b, r'''                    who, wtext = self.speaking_state(time.monotonic())
                    if who == "buddy":
                        b = bytes(len(b))
                    elif who == "alert":             # the microphone stays open; remember what was playing
                        alert_text, alert_t = wtext, time.monotonic()
''', r'''                    who, wtext = self.speaking_state(time.monotonic())
                    if who == "playing":             # heard now = the loudspeaker (or the user talking over it)
                        alert_text, alert_t = wtext or alert_text, time.monotonic()
''')
sub(b, r'''                        if alert_text and time.monotonic() - alert_t < 5.0:
                            kept = strip_echo(text, alert_text)
                            if kept != text:
                                log(f"a warning was playing: {len(text.split()) - len(kept.split())} of "
                                    f"{len(text.split())} heard words were the warning's")
                            text = kept
                            if not text:
                                continue
                        ws = [w.get("conf", 0.0) for w in res.get("result", []) if w.get("word") != "[unk]"]
                        self.on_sentence(text, sum(ws) / len(ws) if ws else 0.0)''', r'''                        ws = [w.get("conf", 0.0) for w in res.get("result", []) if w.get("word") != "[unk]"]
                        conf = sum(ws) / len(ws) if ws else 0.0
                        since = time.monotonic() - alert_t
                        if since < 0.9:              # something is (or just was) being played
                            cmd = barge_in(text, alert_text, conf)
                            if cmd is None:
                                log(f"ignored {len(text.split())} heard words: the loudspeaker was playing")
                                continue
                            log(f"the user interrupted the playback: {cmd}")
                            text = {"stop": "stop", "sleep": "bye", "wake": "hey buddy"}[cmd]
                        elif since < 3.0 and is_echo(text, alert_text):
                            log(f"ignored {len(text.split())} heard words: they match what was just played")
                            continue
                        self.on_sentence(text, conf)''')
print("patched")
