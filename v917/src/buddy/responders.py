"""SafeStep buddy: routing and deterministic answers built ONLY from SafeStep's published state.

Honesty rules (apply to every function here):
- surroundings come only from the demo's current state (camera objects, close-range sensors), with the
  uncertainty said out loud; stale or missing data is said to be unknown;
- never "clear" / "safe" / "nothing ahead", never a direction to walk;
- labels are only named when the demo's own naming rule trusted them (otherwise "an object");
- the only distance ever spoken is the close-range sensors' own threshold ("within about 30 centimetres"),
  and only from a fresh, valid reading.
"""
import re

STALE_S = 2.5          # state older than this = SafeStep is not updating
FOLLOWUP_S = 90.0      # a scene follow-up must come within this time of a scene answer

# Order matters: first match wins.
INTENTS = [
    ("delete_recordings", r"\b(delete|erase|remove) (my |the |all )?(recordings?|transcripts?|what i said)\b"),
    ("forget", r"\b(start over|new conversation|forget (everything|that|what i said)|clear (the |our )?conversation)\b"),
    ("stop", r"^(stop|quiet|be quiet|shut up|cancel|enough|stop talking)\b|\bstop talking\b"),
    # answered from this session's memory, not the model (replay 01:50: muddled answers to "do you remember my name")
    ("name", r"\b(what'?s|what is|do you (know|remember)|tell me|say) my name\b|\bwho am i\b"),
    ("repeat_warning", r"\b(repeat|say|what was) (the )?(last )?warning\b|\blast warning\b|\bwhat was the warning\b"),
    ("simpler", r"\b(say (that|it) (more )?simply|simpler|simply|in simple words|plain words|shorter|"
                r"i don'?t understand|explain (that|it))\b"),
    ("repeat", r"^(repeat|again|pardon|sorry)\b|\b(say (that|it) again|repeat (that|it)|what did you say|"
               r"come again)\b"),
    ("status", r"\b(status|system|are you (working|ok|okay)|battery|is everything (working|ok|okay)|health)\b"),
    ("scene", r"\b(describe|what do you see|what can you see|what'?s (around|ahead|in front|there)|"
              r"what is (around|ahead|in front|there)|look around|scene|surroundings|obstacles?|"
              r"in front|front of me|ahead of me|around me|anything ahead|is it clear|clear ahead|"
              r"what (do you|can you) (sense|detect)|who is there|anyone (there|here))\b"),
    ("safety", r"\b(how far|distance|is it safe|safe to|which way|where (should|do|can) i (go|walk|turn)|"
               r"directions?|lead me|guide me|can i (walk|go|cross)|clear|safe|safely|blocked|"
               r"ahead|road|path|(this|that|my|which) way|street|route|crossing|cross|"
               r"how close|too close|near me|close to me)\b"),
]

# A follow-up to a scene answer ("is the person still there?", "is it moving?") goes back to the scene state,
# never to the language model (2026-11-13 00:24: the model invented "The person is still there").
FOLLOWUP = (r"\b(it|that|this|they|them|he|she|him|her|person|people|object|thing|still|there|moving|"
            r"close|near|far|big|small|left|right|where|now|gone)\b")


def clean_transcript(text):
    """Drop a leading 'listening'/'buddy' picked up from the buddy's own cue over Bluetooth."""
    words = (text or "").split()
    while words and words[0].lower() in ("listening", "listen", "listing", "buddy", "body"):
        words = words[1:]
    return " ".join(words)


# --- v9.17 (owner 2026-11-25): extra intents, used ONLY when the caller asks for them (extra=...) -----------------
# "weather": answered from a free online service when the Jetson has internet (buddy/weather.py);
# "find": "do you see a chair?" answered from the camera state;  "guide": "can you guide me?" answered from the
# camera state and the floor picture published with --guide. Without `extra` the routing is exactly as before.
EXTRA_INTENTS = [
    ("weather", r"\b(weather|whether|temperature|forecast|rain(ing|y)?|umbrella|sunny|humid(ity)?|"
                r"how (hot|cold|warm) is it|is it (hot|cold|warm) (outside|today|now))\b"),
    ("guide", r"\b(guide me|can you guide|which way (should|do|can|shall|must) i|which way to (go|walk|turn|move)|where (should|do|can|shall) i (go|walk|move|turn)|"
              r"how (do|can|should) i (get|go|walk|move) (past|around|forward|ahead)|what should i do|"
              r"help me (walk|move|go|get around|get past)|lead me|(should|can|shall) i (go|move|turn|walk) "
              r"(left|right|forward|ahead|straight)|left or right|is (the|my) (way|path) (open|blocked))\b"),
    ("find", r"\b(do you see|can you see|did you see|you see (a|an|any|the|my)|is there|are there|"
             r"where is|where'?s|where are|can you find|look for|find (a|an|the|my))\b"),
]
# v9.17 (owner 25 Nov): questions about Buddy and about the project get fixed, true answers. The speech model may
# hear "safe step" as "save step", "safe steps", "safe stop" ...
SAFESTEP_RX = r"(safe|save|say|same|self)[ -]?(step|steps|stepped|stop|stuff|stay)"
ABOUT = [
    ("safestep", r"\b" + SAFESTEP_RX + r"\b|\b(this|the|your) (device|project|system|wearable|prototype)\b|"
                 r"\bhow (do|does) (you|it|this) work\b"),
    ("abilities", r"\bwhat (can|could|do) you do\b|\bhow can you help\b|\bwhat are you (able|capable)\b|"
                  r"\byour (features|abilities|functions)\b|\bwhat (questions )?can i ask\b"),
    ("buddy", r"\bintroduce (yourself|your self|you)\b|\bintroduction\b|\bwho are you\b|\bwhat are you\b|"
              r"\b(what'?s|what is|tell me) your name\b|\babout (yourself|your self|you)\b|\bare you (an? )?(ai|robot|"
              r"human|person|real)\b|\bwho (made|built|created|designed) you\b"),
]
DETAIL_RX = (r"\b(which|how many|how much|computer|sensors?|camera|speaker|battery|cost|price|who|when|where|why|"
             r"model|jetson|water|microphone|internet|wifi)\b")
ABOUT_TEXT = {
    "buddy": "I'm Buddy, the voice assistant inside SafeStep. I can tell you what the camera sees, help you get "
             "around an obstacle, tell you the weather, and chat with you. I'm a small AI that runs on this "
             "device, so I can be wrong.",
    "safestep": "SafeStep is a wearable assistant for people who are blind or have low vision. A camera and four "
                "distance sensors watch for obstacles and water, and it speaks a warning that says where the "
                "obstacle is. I'm Buddy, its voice assistant. It is a student prototype, so it is not yet proven "
                "for walking alone.",
    "abilities": "You can ask me what is in front of you, whether I see a chair or a person, or to guide you "
                 "around an obstacle. I can tell you the weather and the time, and we can just talk. Say bye when "
                 "you want me to stop listening.",
}


def about_topic(text):
    """'safestep' | 'abilities' | 'buddy' for a question about the project or about Buddy, else None. A question
    that is really about walking ("is it safe to step forward") is left to the safety answer."""
    t = (text or "").lower()
    if re.search(r"\bsafe to\b|\bis it safe\b|\bcan i (step|walk|go)\b", t):
        return None
    for name, pat in ABOUT:
        if re.search(pat, t):
            if name == "safestep" and re.search(DETAIL_RX, t):
                return None              # a detail question ("which computer does SafeStep use"): the model knows
            return name
    return None


# 25 Nov 22:15 timing run: "i want to cook dinner tonight" was taken as a weather follow-up because of "tonight".
# A follow-up is only a short phrase about the time or place: "what about tomorrow", "and in mumbai", "tonight".
# 26 Nov 05:54 (device run): "but what about tomorrow" was not taken as a follow-up (only and / so / okay were
# allowed in front) and went to the model. Any filler word in front is fine now; the rest stays anchored, so
# "i want to cook dinner tonight" is still not a weather question.
_WF_LEAD = r"((and|so|ok|okay|but|then|now|well|oh|alright|also|please|buddy|hey buddy) )*"
_WF_TIME = (r"(for |on )?(tomorrow|today|tonight|later|this (evening|afternoon|week)|the day after( tomorrow)?|"
            r"tomorrow (morning|evening|night))")
WEATHER_FOLLOWUP = ("^" + _WF_LEAD + r"((what|how) about |what will it be (like )?|how will it be |and )?"
                    r"(" + _WF_TIME + r"( in [a-z ]+)?|in [a-z ]+)( then| too| please| instead| buddy)*$|"
                    "^" + _WF_LEAD + r"(what|how) about (the )?(weather|rain|temperature)")
KEEP_FIRST = ("delete_recordings", "forget", "stop", "name", "repeat_warning", "simpler", "repeat")

# what the user may call an object -> the detector's label
OBJECT_WORDS = {
    "chair": "chair", "chairs": "chair", "stool": "chair", "seat": "chair",
    "person": "person", "people": "person", "someone": "person", "somebody": "person", "anyone": "person",
    "anybody": "person", "man": "person", "woman": "person", "human": "person",
    "table": "dining table", "desk": "dining table", "sofa": "couch", "couch": "couch", "bed": "bed",
    "bench": "bench", "bottle": "bottle", "cup": "cup", "laptop": "laptop", "phone": "cell phone",
    "mobile": "cell phone", "book": "book", "bag": "backpack", "backpack": "backpack", "handbag": "handbag",
    "suitcase": "suitcase", "tv": "tv", "television": "tv", "screen": "tv", "monitor": "tv",
    "plant": "potted plant", "dog": "dog", "cat": "cat", "bicycle": "bicycle", "bike": "bicycle",
    "car": "car", "door": None, "wall": None, "stairs": "step or stairs", "steps": "step or stairs",
    "obstacle": "*", "obstacles": "*", "anything": "*", "something": "*", "object": "*", "objects": "*",
}
BAG_LABELS = ("backpack", "handbag", "suitcase")


def asked_object(text):
    """('chair', 'chair') = (the user's word, the detector's label) for the first known object word, else
    (None, None). Label None = something the camera has no name for (door, wall); '*' = any obstacle."""
    for w in re.findall(r"[a-z']+", (text or "").lower()):
        if w in OBJECT_WORDS:
            return w, OBJECT_WORDS[w]
    return None, None


def classify(text, last_intent=None, since_last_s=1e9, extra=()):
    t = (text or "").lower().strip()
    if not t:
        return "empty"
    if extra:
        # v9.17 (25 Nov run): "tell me a joke and then explain it" was taken as "say it more simply" and repeated
        # the weather. A joke / story request, or "explain it" right after a chat answer, belongs to the conversation.
        if about_topic(t):
            return "about"
        if re.search(SAFESTEP_RX, t) and not re.search(r"\bsafe to\b|\bis it safe\b", t):
            return "chat"                # the project's name is not a safety question
        if re.search(r"\b(joke|jokes|story|riddle|poem|sing)\b", t) or \
                (last_intent == "chat" and since_last_s < FOLLOWUP_S and re.search(r"\bexplain\b", t)):
            return "chat"
        for name, pat in INTENTS:                    # stop / forget / name / repeat ... keep their priority
            if name in KEEP_FIRST and re.search(pat, t):
                return name
        for name, pat in EXTRA_INTENTS:
            if name in extra and re.search(pat, t):
                if name == "find" and asked_object(t)[0] is None:
                    continue                         # "is there ..." without an object word: ordinary routing
                return name
        if "weather" in extra and last_intent == "weather" and since_last_s < FOLLOWUP_S \
                and len(t.split()) <= 6 and re.search(WEATHER_FOLLOWUP, t):
            return "weather"
    for name, pat in INTENTS:
        if re.search(pat, t):
            return name
    if last_intent == "scene" and since_last_s < FOLLOWUP_S and re.search(FOLLOWUP, t):
        return "scene"
    return "chat"


def state_problem(state, now):
    if state is None:
        return "SafeStep is not running, so I have no information."
    age = now - state.get("t_mono", -1e9)
    if age > STALE_S:
        return "SafeStep has not updated for a few seconds, so my information may be out of date."
    return None


def repeat_warning(state, now):
    p = state_problem(state, now)
    if p and state is None:
        return p
    lw = (state or {}).get("last_warning")
    if not lw:
        return "No warning has been given yet."
    age = lw["age_s"] + max(0.0, now - state["t_mono"])
    when = ("just now" if age < 5 else f"about {int(round(age))} seconds ago" if age < 60
            else "more than a minute ago")
    msg = f"The last warning, {when}, was: {lw['text'].rstrip('.')}."
    return (p + " " + msg) if p else msg


def status_report(state, now, stt_ok, llm_ok, tof_state=None, demo=False):
    if demo:                                         # demo mode: no fault list (it is in the log)
        return " ".join(["SafeStep is running."] + (["Voice commands on."] if stt_ok else [])
                        + (["Conversation on."] if llm_ok else []))
    p = state_problem(state, now)
    if state is None:
        return p + (" Voice commands are available." if stt_ok else "")
    parts = []
    if p:
        parts.append(p)
    cam = state.get("camera_problems") or []
    if cam:
        parts.append("Camera problem: " + ", ".join(cam) + ". Obstacle warnings are not reliable.")
    else:
        parts.append("Camera working. Obstacle warnings are active.")
    deg = [d for d in (state.get("degraded") or []) if d]
    if deg:
        parts.append("Not fully working: " + "; ".join(deg) + ".")
    s = state.get("sensors")
    if s is None:
        parts.append("Close-range sensors are not connected to this program.")
    elif s.get("link") != "ok":
        parts.append("Close-range sensors: no data. Their own buzzer works separately.")
    else:
        parts.append("Close-range sensors connected.")
    if tof_state is not None:
        parts.append(tof_state)
    if state.get("voice") == "muted":
        parts.append("Voice is muted.")
    parts.append(("Voice commands on. " if stt_ok else "Voice commands are not installed. ") +
                 ("Conversation on." if llm_ok else "Conversation is not available."))
    return " ".join(parts)


def _close_sensors(state, near_mm=300):
    """Fresh, valid close-range readings under the ESP32's own 30 cm threshold: [(label, mm)]."""
    s = (state or {}).get("sensors") or {}
    if s.get("link") != "ok":
        return None                    # unknown, not "nothing close"
    out = []
    for z in (s.get("zones") or {}).values():
        if z.get("state") == "ok" and z.get("mm") is not None and z["mm"] < near_mm:
            out.append((z.get("label") or "a", z["mm"]))
    return out


def scene_description(state, now, simple=False, demo=False):
    if demo:
        return demo_scene(state, now)
    p = state_problem(state, now)
    if p:
        return p + " I can't describe the scene."
    if state.get("camera_problems"):
        return "The camera is not working properly, so I can't describe the scene."
    objs = state.get("objects") or []
    close = _close_sensors(state)
    parts = []
    if not objs:
        parts.append("The camera doesn't recognise anything right now, but it can miss things, so that "
                     "doesn't mean the way is clear.")
    else:
        order = {"ahead": 0, "left": 1, "right": 2}
        # v9.17: things without a name are counted per direction, not listed one by one ("3 things I can't name
        # ahead"); a single one is worded as before ("something I can't name ahead").
        WH = {"ahead": "ahead", "left": "to the left", "right": "to the right"}
        items, unnamed = [], {}
        for o in sorted(objs, key=lambda o: (not o.get("in_path"), order.get(o.get("pos"), 3))):
            name = o.get("name")
            where = WH.get(o.get("pos"), "")
            if not name:
                unnamed[where] = unnamed.get(where, 0) + 1
                continue
            item = f"{('an ' if name[:1].lower() in 'aeiou' else 'a ') + name} {where}".strip()
            if item not in items:
                items.append(item)
        head, more = items[:3], len(items) - 3
        if more > 0:
            head.append(f"{more} more")
        for where, k in unnamed.items():
            head.append((("something" if k == 1 else f"{k} things") + f" I can't name {where}").strip())
        said = head[0] if len(head) == 1 else ", ".join(head[:-1]) + (", and " if len(head) > 2 else " and ") + head[-1]
        parts.append("The camera shows what looks like " + said
                     + ". It can be wrong, and it can't tell how far away things are.")
    if close:
        labels = ", ".join(sorted({l for l, _ in close}))
        parts.append(f"The close-range sensor on the {labels} side also detects something within about "
                     f"30 centimetres.")
    elif close is None:
        parts.append("The close-range sensors are not reporting right now.")
    if simple:
        return parts[0].split(". It can be wrong")[0] + "."
    return " ".join(parts)


# --- v9.17: answers for "do you see a chair?" and "can you guide me?" (state only; said with their limits) --------
def _where_words(pos):
    return {"ahead": "ahead of you", "left": "to your left", "right": "to your right"}.get(pos, "in view")


def _a(name):
    return ("an " if name[:1].lower() in "aeiou" else "a ") + name


def find_answer(state, now, word, label, demo=False):
    """'Do you see a chair?' from the camera state: the detector's current label is enough to say 'what looks like'."""
    if demo:
        return demo_find(state, now, word, label)
    p = state_problem(state, now)
    if p:
        return p + " I can't check that."
    if state.get("camera_problems"):
        return "The camera is not working properly, so I can't check that."
    if label is None:
        return (f"The camera has no name for a {word}, so I can't look for one. "
                "Ask me what is in front of you and I will tell you what it shows.")
    objs = state.get("objects") or []
    if label == "*":
        if not objs:
            return ("The camera doesn't show an obstacle right now. It can miss things, so that doesn't mean "
                    "the way is clear.")
        return scene_description(state, now)
    labels = BAG_LABELS if label in BAG_LABELS else (label,)
    hits = [o for o in objs if (o.get("label_raw") in labels or o.get("name") in labels)]
    if not hits:
        return f"I don't see {_a(word)} right now. The camera can miss things."
    order = {"ahead": 0, "left": 1, "right": 2}
    hits.sort(key=lambda o: (not o.get("in_path"), order.get(o.get("pos"), 3)))
    o = hits[0]
    more = len(hits) - 1
    out = f"Yes, the camera shows what looks like {_a(word)} {_where_words(o.get('pos'))}."
    if o.get("in_path"):
        out += " It is in your path."
    if more > 0:
        out += f" I see {more} more."
    return out + " It can be wrong, and it can't tell how far away it is."


def guide_answer(state, now, demo=False):
    """'Can you guide me?' Uses the demo's own side choice (state['guide'], published only with --guide): the same
    rule as the spoken warnings, so Buddy and the warnings never disagree. Never says the way is clear."""
    if demo:
        return demo_guide(state, now)
    p = state_problem(state, now)
    if p:
        return p + " I can't guide you right now. Please pause."
    if state.get("camera_problems"):
        return "The camera is not working properly, so I can't guide you. Please pause."
    g = state.get("guide")
    in_path = [o for o in (state.get("objects") or []) if o.get("in_path")]
    if g is None:
        return ("Guidance is switched off in this start. I can tell you what the camera shows. "
                + scene_description(state, now))
    if not g.get("obstacle") and not in_path:
        return ("The camera doesn't show an obstacle in your path right now. It can miss things, so go slowly "
                "and listen for my warnings.")
    name = g.get("name") or next((o.get("name") for o in in_path if o.get("name")), None)
    where = _where_words(g.get("where") or (in_path[0].get("pos") if in_path else "ahead"))
    if name == "step or stairs":
        return f"There may be a step or stairs {where}. Please stop. I can't guide you past steps."
    what = _a(name) if name else "an obstacle"
    side = g.get("side") if g.get("obstacle") else None
    if side in ("left", "right"):
        return (f"There is what looks like {what} {where}. The floor on your {side} looks open, so move {side}, "
                "slowly. I can be wrong.")
    return f"There is what looks like {what} {where}, and I can't find an open side. Please pause."


# --- demo mode (owner 26 Nov 2026; Buddy started with --demo-mode). OFF: none of this is reached. ----------------
# Plain wording: what the camera shows and where. No fault, sensor-state or "it can be wrong" sentences (faults are
# in the log). A distance is said ONLY when the state carries a reading for that object; nothing is ever invented.
DEMO_NO_VIEW = "I can't see anything right now."


def _demo_ok(state, now):
    return state is not None and not state_problem(state, now) and not state.get("camera_problems")


def _demo_where(o):
    cx = o.get("cx")
    if isinstance(cx, (int, float)) and not isinstance(cx, bool):
        return ("to your left" if cx < 0.2 else "ahead, a little to your left" if cx < 0.4 else
                "ahead" if cx <= 0.6 else "ahead, a little to your right" if cx <= 0.8 else "to your right")
    return {"ahead": "ahead", "left": "to your left", "right": "to your right"}.get(o.get("pos"), "in view")


def _demo_dist(o):
    """', about 1.8 metres away' from the object's own reading (dist_m), '' when there is none."""
    z = o.get("dist_m")
    if isinstance(z, bool) or not isinstance(z, (int, float)) or not (0.05 <= z <= 5.0):
        return ""
    m = round(float(z), 1)
    if m < 1.0:
        return f", about {max(10, int(round(m * 100)))} centimetres away"
    return f", about {m:g} metre{'' if m == 1 else 's'} away"


def _demo_sorted(objs):
    order = {"ahead": 0, "left": 1, "right": 2}
    return sorted(objs, key=lambda o: (not o.get("in_path"), order.get(o.get("pos"), 3)))


def _demo_kind(o):
    """What to call it (owner 26 Nov): the name, else the detector's own class label; None when it has no label
    (a shape from the depth layer) -> 'an object'."""
    # later the same day: ONE rule for warnings and for Buddy. "name" is set by the detector only when the
    # naming rule passes (confidence threshold, common class); the raw label alone is not said.
    lab = o.get("name")
    return str(lab) if lab else None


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
    if not items:
        parts = ["I don't see anything in front of you right now."]
    else:
        def there(x, also=""):
            return ("There are" if x[:1].isdigit() else "There is") + also + " " + x + "."
        parts = [there(items[0])] + [there(x, " also") for x in items[1:4]]
        if len(items) > 4:
            parts.append(f"And {len(items) - 4} more.")
    close = _close_sensors(state)
    if close:
        parts.append("Something is very close on the " + ", ".join(sorted({l for l, _ in close})) + " side.")
    return " ".join(parts)


def demo_find(state, now, word, label):
    if not _demo_ok(state, now):
        return DEMO_NO_VIEW
    if label is None:
        return f"I don't know how to spot {_a(word)}. Ask me what is in front of you."
    if label == "*":
        return demo_scene(state, now)
    labels = BAG_LABELS if label in BAG_LABELS else (label,)
    hits = _demo_sorted([o for o in (state.get("objects") or [])
                         if (o.get("label_raw") in labels or o.get("name") in labels)])
    if not hits:
        return f"I don't see {_a(word)} right now."
    o = hits[0]
    out = f"Yes, there is {_a(word)} {_demo_where(o)}{_demo_dist(o)}."
    if o.get("in_path"):
        out += " It is in your path."
    if len(hits) > 1:
        out += f" I see {len(hits) - 1} more."
    return out


def demo_guide(state, now):
    if not _demo_ok(state, now):
        return "I can't guide you right now. Please pause."
    g = state.get("guide")
    in_path = [o for o in (state.get("objects") or []) if o.get("in_path")]
    if g is None:
        return demo_scene(state, now)
    if not g.get("obstacle") and not in_path:
        return "I don't see an obstacle in your path right now. Go slowly and listen for my warnings."
    name = g.get("name") or next((o.get("name") for o in in_path if o.get("name")), None)
    where = _where_words(g.get("where") or (in_path[0].get("pos") if in_path else "ahead"))
    if name == "step or stairs":
        return f"There is a step or stairs {where}. Please stop."
    what = _a(name) if name else "an obstacle"
    side = g.get("side") if g.get("obstacle") else None
    if side in ("left", "right"):
        return f"There is {what} {where}. The floor on your {side} looks open, so move {side}, slowly."
    return f"There is {what} {where}. Please pause."
