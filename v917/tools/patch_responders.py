"""v9.17: add the weather / find / guide routing and answers to buddy/responders.py. Usage: patch_responders.py FILE"""
import ast
import sys

p = sys.argv[1]
s = open(p, encoding="utf-8", newline="").read()
if "EXTRA_INTENTS" in s:
    sys.exit("already patched")

OLD = '''def classify(text, last_intent=None, since_last_s=1e9):
    t = (text or "").lower().strip()
    if not t:
        return "empty"
    for name, pat in INTENTS:'''
assert s.count(OLD) == 1

NEW = r'''# --- v9.17 (owner 2026-11-25): extra intents, used ONLY when the caller asks for them (extra=...) -----------------
# "weather": answered from a free online service when the Jetson has internet (buddy/weather.py);
# "find": "do you see a chair?" answered from the camera state;  "guide": "can you guide me?" answered from the
# camera state and the floor picture published with --guide. Without `extra` the routing is exactly as before.
EXTRA_INTENTS = [
    ("weather", r"\b(weather|temperature|forecast|rain(ing|y)?|umbrella|sunny|humid(ity)?|"
                r"how (hot|cold|warm) is it|is it (hot|cold|warm) (outside|today|now))\b"),
    ("guide", r"\b(guide me|can you guide|which way|where (should|do|can|shall) i (go|walk|move|turn)|"
              r"how (do|can|should) i (get|go|walk|move) (past|around|forward|ahead)|what should i do|"
              r"help me (walk|move|go|get around|get past)|lead me|(should|can|shall) i (go|move|turn|walk) "
              r"(left|right|forward|ahead|straight)|left or right|is (the|my) (way|path) (open|blocked))\b"),
    ("find", r"\b(do you see|can you see|did you see|you see (a|an|any|the|my)|is there|are there|"
             r"where is|where'?s|where are|can you find|look for|find (a|an|the|my))\b"),
]
WEATHER_FOLLOWUP = r"\b(tomorrow|today|tonight|later|this (evening|afternoon|week)|and in|what about|how about)\b"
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
        for name, pat in INTENTS:                    # stop / forget / name / repeat ... keep their priority
            if name in KEEP_FIRST and re.search(pat, t):
                return name
        for name, pat in EXTRA_INTENTS:
            if name in extra and re.search(pat, t):
                if name == "find" and asked_object(t)[0] is None:
                    continue                         # "is there ..." without an object word: ordinary routing
                return name
        if "weather" in extra and last_intent == "weather" and since_last_s < FOLLOWUP_S \
                and re.search(WEATHER_FOLLOWUP, t):
            return "weather"
    for name, pat in INTENTS:'''
s = s.replace(OLD, NEW)

s += r'''

# --- v9.17: answers for "do you see a chair?" and "can you guide me?" (state only; said with their limits) --------
def _where_words(pos):
    return {"ahead": "ahead of you", "left": "to your left", "right": "to your right"}.get(pos, "in view")


def _a(name):
    return ("an " if name[:1].lower() in "aeiou" else "a ") + name


def find_answer(state, now, word, label):
    """'Do you see a chair?' from the camera state: the detector's current label is enough to say 'what looks like'."""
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


def guide_answer(state, now):
    """'Can you guide me?' Uses the demo's own side choice (state['guide'], published only with --guide): the same
    rule as the spoken warnings, so Buddy and the warnings never disagree. Never says the way is clear."""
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
'''
ast.parse(s)
open(p, "w", encoding="utf-8", newline="").write(s)
print("responders patched")
