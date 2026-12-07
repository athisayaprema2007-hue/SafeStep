#!/usr/bin/env python3
"""v9.17 change 17 (owner's device run of 26 Nov 05:53, log v917_20261126-055327). Run from the v917 folder.
(1) weather follow-up: "but what about tomorrow" was not a follow-up (only and / so / okay were allowed in front).
(2) demo-mode scene: objects are named with the detector's class label, duplicates grouped, no label -> "an object".
(3) cut-off: end of speech after 1.1 s without a new word (was 0.5 s); no cue while the user speaks again; a sentence
    that goes on within 4.5 s is joined to the question before it.
(4) lost question: while a WARNING or one of Buddy's short cues plays, the user's words are kept (the played words
    are taken out) instead of everything being thrown away. Buddy's own answers are still not listened to."""


def sub(p, old, new, n=1):
    s = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
    assert s.count(old) == n, (p, old[:70], s.count(old))
    open(p, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))


# --------------------------------------------------------------------------------------------- buddy/responders.py
r = "src/buddy/responders.py"
sub(r, '''WEATHER_FOLLOWUP = (r"^(and |so |ok(ay)? )?((what|how) about )?(in [a-z ]+|tomorrow|today|tonight|later|"
                    r"this (evening|afternoon|week)|the day after)( then| too)?$|^(and )?(what|how) about (the )?"
                    r"(weather|rain|temperature)")''', '''# 26 Nov 05:54 (device run): "but what about tomorrow" was not taken as a follow-up (only and / so / okay were
# allowed in front) and went to the model. Any filler word in front is fine now; the rest stays anchored, so
# "i want to cook dinner tonight" is still not a weather question.
_WF_LEAD = r"((and|so|ok|okay|but|then|now|well|oh|alright|also|please|buddy|hey buddy) )*"
_WF_TIME = (r"(for |on )?(tomorrow|today|tonight|later|this (evening|afternoon|week)|the day after( tomorrow)?|"
            r"tomorrow (morning|evening|night))")
WEATHER_FOLLOWUP = ("^" + _WF_LEAD + r"((what|how) about |what will it be (like )?|how will it be |and )?"
                    r"(" + _WF_TIME + r"( in [a-z ]+)?|in [a-z ]+)( then| too| please| instead| buddy)*$|"
                    "^" + _WF_LEAD + r"(what|how) about (the )?(weather|rain|temperature)")''')
sub(r, '''def demo_scene(state, now):
    if not _demo_ok(state, now):
        return DEMO_NO_VIEW
    items, unnamed = [], {}
    for o in _demo_sorted(state.get("objects") or []):
        where = _demo_where(o)
        if not o.get("name"):
            unnamed[where] = unnamed.get(where, 0) + 1
            continue
        item = f"{_a(o['name'])} {where}{_demo_dist(o)}"
        if item not in items:
            items.append(item)
    for where, k in unnamed.items():
        items.append(("an obstacle" if k == 1 else f"{k} obstacles") + " " + where)
    if not items:''', '''def _demo_kind(o):
    """What to call it (owner 26 Nov): the name, else the detector's own class label; None when it has no label
    (a shape from the depth layer) -> 'an object'."""
    lab = o.get("name") or o.get("label_raw")
    return None if (not lab or str(lab).startswith("unnamed")) else str(lab)


def _demo_plural(word):
    if word == "person":
        return "people"
    return word + ("es" if word.endswith(("s", "x", "ch", "sh")) else "s")


def demo_scene(state, now):
    if not _demo_ok(state, now):
        return DEMO_NO_VIEW
    WH = {"ahead": "ahead", "left": "to your left", "right": "to your right"}
    groups, order = {}, []                           # (kind, coarse side) -> its objects, in-path first
    for o in _demo_sorted(state.get("objects") or []):
        key = (_demo_kind(o), o.get("pos"))
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(o)
    items = []
    for key in sorted(order, key=lambda k: k[0] is None):        # things with a label first, "objects" last
        kind, pos = key
        objs = groups[key]
        if len(objs) == 1:                           # one: exact place, and its distance if it has a reading
            items.append(f"{_a(kind) if kind else 'an object'} {_demo_where(objs[0])}{_demo_dist(objs[0])}")
        else:                                        # duplicates grouped: "2 chairs ahead"
            items.append(f"{len(objs)} {_demo_plural(kind) if kind else 'objects'} {WH.get(pos, 'in view')}")
    if not items:''')

# ------------------------------------------------------------------------------------------------- buddy/buddy.py
b = "src/buddy/buddy.py"
sub(b, '''def converse_step(awake, text, conf=1.0, min_conf=0.5):''', '''MERGE_S = 4.5      # a sentence that comes this soon after the question before it is the same question going on


def keepable(played, prio):
    """While THIS is playing the user's words are kept (owner 26 Nov: the microphone must not be blank during
    alerts): a SafeStep warning (priority 2 or 3) or one of Buddy's own short fixed phrases. Buddy's answers are
    not in this list: what is heard while they play is still thrown away (it would be Buddy hearing himself)."""
    try:
        if int(prio) >= 2:
            return True
    except (TypeError, ValueError):
        pass
    p_ = (played or "").strip()
    return bool(p_) and any(p_.endswith(c) for c in CUES + [TOOL_CUE, WAKE_REPLY])


def converse_step(awake, text, conf=1.0, min_conf=0.5):''')
sub(b, '''        if my_turn != self.turn:
            return
        if text is None:
            self.cue_i += 1''', '''        if my_turn != self.turn:
            return
        if time.monotonic() - getattr(self, "t_voice", -1e9) < 0.7:
            return                                 # 26 Nov: the user is speaking again - no "One moment" over them
        if text is None:
            self.cue_i += 1''')
sub(b, '''        # line or a warning alike. ('alert' kept the microphone open for an hour; warning words leaked through.)
        return "playing", str(sp.get("text") or "")''', '''        # line or a warning alike. ('alert' kept the microphone open for an hour; warning words leaked through.)
        self.play_prio = sp.get("prio")            # 26 Nov: warnings and cues no longer blank the microphone
        return "playing", str(sp.get("text") or "")''')
sub(b, '''        if self.sess.touch():
            log("conversation context expired after 10 minutes without talking")
        intent = converse_route(''', '''        if self.sess.touch():
            log("conversation context expired after 10 minutes without talking")
        # 26 Nov (device run): "can you help me make a cup of ... tea" was answered after "of". A sentence that
        # follows the question before it within MERGE_S is the same question going on: the first answer is
        # dropped and the whole sentence is asked. (Needs the recogniser's timing, so only from the microphone.)
        prev = getattr(self, "last_ask", None)
        if tm is not None and prev is not None and prev[2] == self.turn \\
                and time.monotonic() - prev[0] < MERGE_S:
            self.stop_chat()
            if self.sess.turns and self.sess.turns[-1][0] == prev[1]:
                self.sess.turns.pop()
            log(f"the user went on speaking: {len(q.split())} more words joined to the {len(prev[1].split())} "
                f"before (one question)")
            q = prev[1] + " " + q
        intent = converse_route(''')
sub(b, '''        self.turn += 1
        self.sorry_n = 0
        tm = dict(tm or {})''', '''        self.turn += 1
        self.sorry_n = 0
        self.last_ask = (time.monotonic(), q, self.turn)
        tm = dict(tm or {})''')
sub(b, '''                alert_text, alert_t = "", -1e9
                t_stream0''', '''                alert_text, alert_t, alert_prio = "", -1e9, None
                t_stream0''')
sub(b, '''                        alert_text, alert_t = wtext or alert_text, time.monotonic()''',
    '''                        alert_text, alert_t = wtext or alert_text, time.monotonic()
                        alert_prio = getattr(self, "play_prio", None)''')
sub(b, '''                        if pt != last_partial:
                            last_partial, t_partial = pt, time.monotonic()''', '''                        if pt != last_partial:
                            last_partial, t_partial = pt, time.monotonic()
                            if pt and who != "playing":
                                self.t_voice = t_partial          # the user is speaking right now''')
sub(b, '''time.monotonic() - t_partial >= getattr(self.a, "end_silence", 0.5):''',
    '''time.monotonic() - t_partial >= getattr(self.a, "end_silence", 1.1):''')
sub(b, '''                              "eos_by": "0.8 s rule" if forced else "recogniser"}''',
    '''                              "eos_by": "end-silence rule" if forced else "recogniser"}''')
sub(b, '''                            if cmd is None:
                                log(f"ignored {len(text.split())} heard words: the loudspeaker was playing")
                                continue
                            log(f"the user interrupted the playback: {cmd}")
                            text = {"stop": "stop", "sleep": "bye", "wake": "hey buddy"}[cmd]''',
    '''                            if cmd is None:
                                # 26 Nov: a warning or a cue is playing -> the user's own words are kept
                                rest = strip_echo(text, alert_text) if keepable(alert_text, alert_prio) else ""
                                if not rest:
                                    log(f"ignored {len(text.split())} heard words: the loudspeaker was playing")
                                    continue
                                log(f"kept {len(rest.split())} of {len(text.split())} heard words: the user spoke "
                                    f"while a warning or a cue was playing")
                                text = rest
                            else:
                                log(f"the user interrupted the playback: {cmd}")
                                text = {"stop": "stop", "sleep": "bye", "wake": "hey buddy"}[cmd]''')
sub(b, '''                            log(f"ignored {len(text.split())} heard words: they match what was just played")
                            continue''', '''                            log(f"ignored {len(text.split())} heard words: they match what was just played")
                            continue
                        elif since < 3.0 and keepable(alert_text, alert_prio):
                            text = strip_echo(text, alert_text) or text   # the warning's words out of the sentence''')
sub(b, '''    ap.add_argument("--end-silence", type=float, default=0.5,''',
    '''    ap.add_argument("--end-silence", type=float, default=1.1,''')

# ------------------------------------------------------------------------------------------ tests/test_demo_mode.py
t = "src/tests/test_demo_mode.py"
sub(t, '''check("D7 on: several things, in-path first; unnamed ones are 'obstacles' with their side",
      outs[0] == "There is a chair ahead. There is also a person to your right. There are also 2 obstacles ahead. "
                 "And 1 more.", outs[0])''', '''check("D7 on: several things, in-path first; things without a label are 'objects' with their side",
      outs[0] == "There is a chair ahead. There is also a person to your right. There are also 2 objects ahead. "
                 "And 1 more.", outs[0])
# 26 Nov device run: the detector's class label is used although the warning rule has not named the object yet
room = state([obj(None, cx=0.458, dist_m=3.21, label_raw="chair", in_path=False),
              obj("person", "right", cx=0.679), obj(None, "right", cx=0.968, label_raw="chair"),
              obj(None, "right", cx=0.9, label_raw="chair"),
              obj(None, label_raw="unnamed (depth geometry)"), obj(None, label_raw="unnamed (depth geometry)"),
              obj(None, "left", label_raw="unnamed (depth geometry)")])
got_room = R.scene_description(room, NOW, demo=True)
check("D7b on: named by the detector's class label and position, duplicates grouped, no label -> 'object', "
      "distance only where there is a reading",
      got_room == "There is a chair ahead, about 3.2 metres away. There is also a person to your right. "
                  "There are also 2 chairs to your right. And 2 more."
      and R.scene_description(state([obj(None, cx=0.5, label_raw="backpack"), obj(None, "left", cx=0.1,
                                                                                    label_raw="unnamed (depth geometry)")]),
                              NOW, demo=True) == "There is a backpack ahead. There is also an object to your left."
      and R._demo_plural("person") == "people" and R._demo_plural("bench") == "benches", got_room)''')
t2 = "src/tests/test_v917.py"
sub(t2, '''check("B12c a warning's own words are removed from what the open microphone heard",''',
    '''ext = ("weather", "find", "guide")
fu = [R.classify(q_, "weather", 10.0, ext) for q_ in
      ("but what about tomorrow", "what about tomorrow", "and tomorrow", "okay so how about tonight",
       "what about tomorrow in delhi", "but what about the rain", "in mumbai", "tomorrow please")]
check("B12d (26 Nov device run) weather follow-ups with a filler word in front reuse the weather tool; an ordinary "
      "sentence with 'tonight' in it does not, and nothing is a follow-up without a weather answer before it",
      fu == ["weather"] * len(fu)
      and R.classify("i want to cook dinner tonight", "weather", 10.0, ext) == "chat"
      and R.classify("but what about tomorrow", "chat", 10.0, ext) == "chat"
      and R.classify("but what about tomorrow", "weather", 500.0, ext) == "chat", fu)
check("B12e (26 Nov) while a warning or a cue plays the user's words are kept; while Buddy's answer plays they "
      "are not; the warning's own echo alone is still nothing",
      BD.keepable("Obstacle on your right. Please pause.", 2) and BD.keepable("Warning, obstacle ahead.", 3)
      and BD.keepable("Buddy, One moment.", 0) and BD.keepable("Buddy, Yes, I'm listening.", 1)
      and not BD.keepable("Buddy, The capital of Japan is Tokyo.", 0) and not BD.keepable("", None)
      and BD.strip_echo("can you help me obstacle on your right please pause make a cup of tea",
                        "Obstacle on your right. Please pause.") == "can you help me make a cup of tea"
      and BD.strip_echo("obstacle on your right please pause", "Obstacle on your right. Please pause.") == "")
import time as _t                                    # noqa: E402
m0, mk = len(asked), b.turn
b.on_sentence("can you help me make a cup of", 0.9, {"t_end": _t.monotonic()})
b.on_sentence("tea", 0.9, {"t_end": _t.monotonic()})
joined = asked[m0:]
b.last_ask = (b.last_ask[0] - 10.0, b.last_ask[1], b.last_ask[2])        # ... and ten seconds later
b.on_sentence("how long does that take", 0.9, {"t_end": _t.monotonic()})
check("B12f (26 Nov) a sentence that goes on right after the question is joined to it and asked whole; a "
      "question ten seconds later is a new one",
      joined[-1:] == ["can you help me make a cup of tea"] and asked[-1] == "how long does that take", asked[m0:])
check("B12c a warning's own words are removed from what the open microphone heard",''')
print("patched")
