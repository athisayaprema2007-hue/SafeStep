#!/usr/bin/env python3
"""v9.17 fix 3 (owner 25 Nov: "introduce yourself" and "what is SafeStep" got no proper answer).
  responders.py  intent "about" (conversation mode only): who Buddy is, what SafeStep is, what Buddy can do;
                 "what is safe step" no longer falls into the safety refusal because of the word "safe"
  safety.py      the model is told the project facts, so other questions about the project can be answered
  buddy.py       speaks the "about" answer
Run from the v917 folder: python tools/patch_run3.py"""


def sub(p, old, new, n=1):
    s = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
    assert s.count(old) == n, (p, old[:60], s.count(old))
    open(p, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))


r = "src/buddy/responders.py"
sub(r, r'''WEATHER_FOLLOWUP = r"''', r'''# v9.17 (owner 25 Nov): questions about Buddy and about the project get fixed, true answers. The speech model may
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
            return name
    return None


WEATHER_FOLLOWUP = r"''')
sub(r, r'''        if re.search(r"\b(joke|jokes|story|riddle|poem|sing)\b", t) or ''',
    r'''        if about_topic(t):
            return "about"
        if re.search(r"\b(joke|jokes|story|riddle|poem|sing)\b", t) or ''')

b = "src/buddy/buddy.py"
sub(b, r'''        elif intent == "find":                     # v9.17: "do you see a chair?" from the camera state''',
    r'''        elif intent == "about":                    # v9.17: who Buddy is / what SafeStep is / what Buddy can do
            self.reply(intent, R.ABOUT_TEXT[R.about_topic(text) or "buddy"])
        elif intent == "find":                     # v9.17: "do you see a chair?" from the camera state''')

s = "src/buddy/safety.py"
sub(s, r'''    "You are Buddy, a warm and friendly conversation partner built into SafeStep, a wearable device. "
''', r'''    "You are Buddy, a warm and friendly conversation partner built into SafeStep, a wearable device. "
    # v9.17 (owner 25 Nov): the facts about the project, so questions about it are answered and not guessed
    "Facts about SafeStep: it is a student prototype of a wearable assistant for people who are blind or have "
    "low vision. A small computer, a Jetson Orin Nano, looks through a camera, recognises objects and the floor, "
    "and speaks short warnings such as 'Chair ahead. Please pause.' through a speaker. A sensor unit with four "
    "distance sensors, left, right, front and back, and a water probe warns about very close things and water. "
    "You, Buddy, are its voice assistant: a small AI language model that runs on the device itself without the "
    "internet; only the weather needs the internet. SafeStep is not yet proven for walking alone. "
''')
print("patched")
