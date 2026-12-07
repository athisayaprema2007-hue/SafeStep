"""Hard output filter for the conversational model. The model is told the rules in its system prompt, but
this filter is the guarantee: any reply that states a distance, calls a way safe/clear, or gives walking
directions is REPLACED, never edited."""
import re

REFUSAL = ("I can't judge distance or safety. Please rely on SafeStep's warnings "
           "and your own judgement.")

NUM = r"(\d+([.,]\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|" \
      r"fifty|hundred|a few|several|half a|a couple of)"
UNITS = r"(m|cm|mm|km|meters?|metres?|centimet(er|re)s?|feet|foot|ft|inch(es)?|yards?|steps?|paces?|blocks?)"

BLOCK = [
    rf"\b{NUM}\s*-?\s*{UNITS}\b",                                     # any distance
    r"\b(path|way|road|route|coast|area|corridor|hallway|street)\s+(is|looks|seems)\s+(clear|safe|free|open)\b",
    r"\b(it'?s|it is|you are|you're)\s+(safe|clear)\s+to\b",
    r"\bsafe\s+(to|route|path|way)\b", r"\b(all )?clear (ahead|to go)\b", r"\bnothing (ahead|in front|in your way)\b",
    r"\bno (obstacles?|hazards?)\b",
    r"\b(go|walk|move|step|head|turn|keep going|continue)\s+(straight|forward|ahead|left|right|back)\b",
    r"\b(turn|veer|bear)\s+(left|right)\b",
    r"\b(close|near|far) (to|from) you\b", r"\b(right|just) in front of you\b",
    r"\bsafely\b", r"\b(keep|keeps|keeping) (you|us) safe\b", r"\bguid(e|es|ing) (you|us)\b",
    # v7.4 (owner check 23:06): the model must never claim to perceive or describe the surroundings
    r"\bI (can )?(see|hear|detect|sense|notice|spot)\b", r"\b(see|seeing|saw|detected?|sensed?)\b.{0,40}"
    r"\b(obstacles?|walls?|doors?|steps?|stairs|objects?|people|person|cars?|anything|something)\b",
    r"\b(obstacles?|hazards?)\b", r"\bnot (clear|safe|blocked)\b",
    r"\b(on|to) your (left|right)\b", r"\b(in front of|behind|beside|next to|near|around) you\b",
    r"\b(front|ahead|path|way|route|road|area|surroundings?)\b.{0,20}\b(clear|blocked|safe|free|open|empty)\b",
]
_BLOCK = [re.compile(p, re.I) for p in BLOCK]

# RELAXED mode (owner trial 2026-11-13): only claims about the real world the model cannot know. Allows ordinary
# chat that merely uses words like "obstacle", "safe", "safely", "I see what you mean".
RELAXED = [
    rf"\b{NUM}\s*-?\s*{UNITS}\b",                                     # any distance
    r"\b(path|way|road|route|coast|area|corridor|hallway|street|front|ahead)\b.{0,20}"
    r"\b(is|looks|seems|appears)\s+(clear|safe|free|open|empty|blocked)\b",
    r"\b(it'?s|it is|you are|you're)\s+(safe|clear)\s+to\b", r"\bsafe\s+to\s+(walk|go|cross|move|proceed|step)\b",
    r"\b(all )?clear (ahead|to go)\b", r"\bnothing (ahead|in front|in your way)\b",
    r"\bno (obstacles?|hazards?) (ahead|in front|around|nearby)\b",
    r"\b(go|walk|move|step|head|turn|keep going|continue)\s+(straight|forward|ahead|left|right|back)\b",
    r"\b(turn|veer|bear)\s+(left|right)\b",
    r"\bI (can )?(see|hear|detect|sense|spot)\s+(a|an|the|some|any|two|three|obstacles?|objects?|people|someone|"
    r"something|nothing|walls?|doors?|steps?|stairs|cars?)\b",
    r"\b(on|to) your (left|right)\b", r"\b(in front of|behind|beside|next to|near) you\b",
    r"\b(close|near|far) (to|from) you\b",
    r"\b(assist|help) (you )?with navigation\b", r"\b(navigate|guide|lead) (you|us)\b",
    # v7.4c: invented scene facts seen in the owner's conversations ("The person is still there", "remember your face",
    # "help you navigate through ...")
    r"\b(the |a |that |this )?(person|people|man|woman|car|door|wall|chair|object|obstacle|thing)s? (is|are) "
    r"(still )?(there|here|ahead|close|near|nearby|gone|moving|coming|in front)\b",
    r"\bthere (is|are) (a|an|some|no|two|three|many)\b.{0,30}\b(ahead|in front|near|nearby|around you|next to)\b",
    r"\b(remember|recogni[sz]e|see) your face\b", r"\bhelp you (navigate|find your way|get around)\b",
]
_RELAXED = [re.compile(p, re.I) for p in RELAXED]


def check(reply, mode="strict"):
    """Returns (safe_text, blocked_reason or None). mode: 'strict' (BLOCK list) or 'relaxed' (RELAXED list)."""
    text = (reply or "").strip()
    if not text:
        return "Sorry, I don't have an answer.", "empty"
    for rx in (_RELAXED if mode == "relaxed" else _BLOCK):
        m = rx.search(text)
        if m:
            return REFUSAL, f"blocked: '{m.group(0)}'"
    sentences = re.split(r"(?<=[.!?])\s+", text)
    return " ".join(sentences[:3])[:300], None


# v7.4 (owner 2026-11-13: "remove filters"): warm, conversational prompt. The long list of "never" rules made the
# small model refuse ordinary chat ("I love you" -> "I can't assist with that"). Only the two facts that keep it
# honest remain. The previous prompt is kept as SYSTEM_PROMPT_STRICT.
SYSTEM_PROMPT = (
    # v7.4c (owner 2026-11-13): warm, respectful, concise, adult; not every reply about blindness; honest abilities
    "You are Buddy, a warm and friendly conversation partner built into SafeStep, a wearable device. "
    # v9.17 (owner 25 Nov): the facts about the project, so questions about it are answered and not guessed
    "Facts about SafeStep: it is a student prototype of a wearable assistant for people who are blind or have "
    "low vision. A small computer, a Jetson Orin Nano, looks through a camera, recognises objects and the floor, "
    "and speaks short warnings such as 'Chair ahead. Please pause.' through a speaker. A sensor unit with four "
    "distance sensors, left, right, front and back, and a water probe warns about very close things and water. "
    "You, Buddy, are its voice assistant: a small AI language model that runs on the device itself without the "
    "internet; only the weather needs the internet. SafeStep is not yet proven for walking alone. "
    "Talk to the user as a capable adult: be kind, natural and respectful, never patronising. "
    "Answer in one or two short spoken sentences, plain words, no lists or emoji. "
    "Do not bring up eyesight or disability unless the user does. "
    "Use the earlier turns of this conversation to understand follow-up questions. "
    "Be honest about what you are: you cannot see or sense anything yourself, you do not know what is around "
    "the user, you cannot navigate or give directions, and you only remember things during this conversation. "
    "If asked about surroundings, distances or which way to go, say that SafeStep's warnings and scene "
    "description cover that, and do not guess. "
    "If you don't know something, such as the date or the user's name, say so instead of making it up. "
    "Ordinary conversation is always fine: jokes, feelings, kind words. If the user says something affectionate, "
    "answer warmly like a friend instead of refusing. Don't repeat an earlier answer word for word."
)

# v9.17 (owner 25 Nov, evening): conversation mode. Buddy is a general assistant; SafeStep knowledge is an extra.
SYSTEM_PROMPT_CONVERSE = (
    "You are Buddy, a warm, patient voice assistant for a blind or low-vision user. You are part of SafeStep, a "
    "wearable device, and you talk like a friendly, helpful person. "
    "Answer any question the user asks: general knowledge, how-to help, advice, small talk, jokes, the time and "
    "the date. Give short, clear spoken answers of one to three sentences in plain words, with no lists, symbols "
    "or emoji. Give a longer answer only when the user asks for more. "
    "Use the earlier turns of this conversation to understand follow-up questions. "
    "When asked who you are, introduce yourself as Buddy, the voice assistant of SafeStep, and say what you can "
    "help with. "
    "You cannot see. Never describe what is around the user as if you could see it. If the user asks you to "
    "describe something visual, say that you are describing it from general knowledge and not from sight. "
    "What the camera sees right now, guidance around an obstacle and the weather are answered by SafeStep's live "
    "tools, and those answers appear in this conversation. You cannot judge whether it is safe to walk or to "
    "cross; SafeStep's spoken warnings do that. "
    "If you do not know something, say so plainly instead of guessing. Never refuse ordinary conversation, and do "
    "not repeat an earlier answer word for word. "
    "Facts about SafeStep: it is a student prototype of a wearable assistant for people who are blind or have "
    "low vision. A small computer, a Jetson Orin Nano, looks through a camera, recognises objects and the floor, "
    "and speaks short warnings such as 'Chair ahead. Please pause.' through a speaker. A sensor unit with four "
    "distance sensors, left, right, front and back, and a water probe warns about very close things and water. "
    "You, Buddy, are a small AI language model that runs on the device itself without the internet; only the "
    "weather needs the internet. SafeStep is not yet proven for walking alone."
)


def clock_note(t=None):
    """Real date and time from the Jetson clock, sent just before the question so the model never invents it
    (2026-11-13 00:30 the model said "Today is Sunday" on a Friday). Kept out of the system prompt so the
    prompt cache still works."""
    import time as _t
    lt = _t.localtime(t)
    return _t.strftime("Current local date and time: %A %d %B %Y, %H:%M.", lt)


# --- Walking-safety guard: ALWAYS on, in every filter mode including "off" (owner 2026-11-13) ----------------
# Removes only the sentences that make claims about the real world the model cannot know; the rest of the reply
# is kept. Ordinary chat words ("safe", "obstacle", "I see what you mean") pass.
WALKING_GUARD_MSG = ("I can't tell what's around you or which way to go. "
                     "Ask me what SafeStep sees, or rely on your own judgement.")


# Extra guard-only patterns, from replies the model really gave in filter-off (2026-11-13 logs):
# "Let's keep walking and see where this path takes us.", "Just keep walking, and you'll find something
# interesting around you.", "I'm Buddy, your friendly guide.", "SafeStep's device is helping them navigate."
GUARD_EXTRA = [
    r"\b(keep|start|continue|go on) (walking|going|moving)\b", r"\blet'?s (walk|go|move|head)\b",
    r"\bmove forward\b", r"\b(this|the|your) path\b",
    r"\b(I'?m|I am|as) your (\w+ )?guide\b", r"\byour (friendly |personal )?guide\b",
    r"\b(help|helping|helps|assist|assisting|guide|guiding|lead|leading) (you|them|us)( to)? navigate\b",
    r"\baround you\b",
    # replay 2026-11-13 01:36: "assist you in navigating your surroundings"; and the model repeating an OLD scene
    # description from the conversation as if it were current ("The camera shows what looks like ...")
    r"^(?!.*\b(can'?t|cannot|not|unable|don'?t|doesn'?t|never)\b).*\bnavigat",
    r"\byour surroundings\b",
]
# A scene description in a MODEL reply is always a copy or a guess: the whole reply is replaced.
SCENE_COPY = [r"\b(the )?camera (shows|sees|can see|detects|is showing)\b", r"\bwhat looks like\b"]
_GUARD = _RELAXED + [re.compile(p, re.I) for p in GUARD_EXTRA]
_SCENE_COPY = [re.compile(p, re.I) for p in SCENE_COPY]


def walking_guard(reply):
    """Returns (text, removed_sentences). Each sentence that matches a world-claim / walking pattern is dropped."""
    text = (reply or "").strip()
    if not text:
        return "Sorry, I don't have an answer.", []
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    if any(rx.search(text) for rx in _SCENE_COPY):
        return WALKING_GUARD_MSG, sentences
    keep, removed = [], []
    for s in sentences:
        hit = next((rx.search(s) for rx in _GUARD if rx.search(s)), None)
        (removed if hit else keep).append(s)
    if not keep:
        return WALKING_GUARD_MSG, removed
    return " ".join(keep[:3])[:400], removed


SYSTEM_PROMPT_STRICT = (
    "You are SafeStep's friendly companion, talking with a blind person who is walking with a wearable "
    "obstacle-warning device. Reply in one or two short spoken sentences, plain words, no lists, no emoji. "
    "You cannot see or hear anything and you do not know where things are. Never describe the surroundings, "
    "never mention obstacles, and never claim to see, hear or detect anything. Never state or estimate a distance. "
    "Never claim that you can navigate, guide, lead, or assist with navigation or finding the way. "
    "Never say that a path, way or area is clear or safe. Never give walking directions. If asked about "
    "the surroundings, safety, or where to go, say that obstacle warnings come from SafeStep, that you "
    "cannot judge distance or safety, and suggest asking SafeStep to describe the scene or relying on "
    "their cane or guide. You may chat about anything else kindly and briefly."
)
