#!/usr/bin/env python3
"""v9.17 fixes after the 25 Nov hardware run: weather city (Chennai heard as 'channel'), joke / explain routing,
scene wording, goodbye heard as 'oh boy'. Run from the v917 folder: python tools/patch_run1.py"""


def sub(p, old, new, n=1):
    s = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
    assert s.count(old) == n, (p, old[:50], s.count(old))
    open(p, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))


r = "src/buddy/responders.py"
sub(r, r'''    ("weather", r"\b(weather|temperature|''', r'''    ("weather", r"\b(weather|whether|temperature|''')
sub(r, r'''    if extra:
        for name, pat in INTENTS:                    # stop''', r'''    if extra:
        # v9.17 (25 Nov run): "tell me a joke and then explain it" was taken as "say it more simply" and repeated
        # the weather. A joke / story request, or "explain it" right after a chat answer, belongs to the conversation.
        if re.search(r"\b(joke|jokes|story|riddle|poem|sing)\b", t) or \
                (last_intent == "chat" and since_last_s < FOLLOWUP_S and re.search(r"\bexplain\b", t)):
            return "chat"
        for name, pat in INTENTS:                    # stop''')
sub(r, r'''                and re.search(WEATHER_FOLLOWUP, t):''',
    r'''                and len(t.split()) <= 6 and re.search(WEATHER_FOLLOWUP, t):''')
sub(r, r'''        items = []
        for o in sorted(objs, key=lambda o: (not o.get("in_path"), order.get(o.get("pos"), 3))):
            name = o.get("name")
            name = (("an " if name[:1].lower() in "aeiou" else "a ") + name) if name else "something I can't name"
            where = {"ahead": "ahead", "left": "to the left", "right": "to the right"}.get(o.get("pos"), "")
            items.append(f"{name} {where}".strip())
        head, more = items[:3], len(items) - 3
        parts.append("The camera shows what looks like " + ", ".join(head) + (f", and {more} more" if more > 0 else "")
                     + ". It can be wrong, and it can't tell how far away things are.")''', r'''        items, unnamed = [], 0
        for o in sorted(objs, key=lambda o: (not o.get("in_path"), order.get(o.get("pos"), 3))):
            name = o.get("name")
            if not name:                 # v9.17: unnamed things are counted once, not listed one by one
                unnamed += 1
                continue
            name = ("an " if name[:1].lower() in "aeiou" else "a ") + name
            where = {"ahead": "ahead", "left": "to the left", "right": "to the right"}.get(o.get("pos"), "")
            item = f"{name} {where}".strip()
            if item not in items:
                items.append(item)
        head, more = items[:3], len(items) - 3
        if more > 0:
            head.append(f"{more} more")
        if unnamed:
            head.append(("one other thing" if head else "something") + " I can't name" if unnamed == 1 else
                        f"{unnamed} " + ("other things" if head else "things") + " I can't name")
        said = head[0] if len(head) == 1 else ", ".join(head[:-1]) + (", and " if len(head) > 2 else " and ") + head[-1]
        parts.append("The camera shows what looks like " + said
                     + ". It can be wrong, and it can't tell how far away things are.")''')

w = "src/buddy/weather.py"
sub(w, r'''_geo_cache = {}
''', r'''_geo_cache = {}
# v9.17 (25 Nov run): the small speech model has no word for some city names and hears another word instead
# ("Chennai" -> "channel"). Built-in pairs, plus "sounds_like" in the config file for the home city.
SOUNDS = {"channel": "chennai", "chenna": "chennai", "channel i": "chennai", "chen i": "chennai"}
ASKED = r"\b(weather|whether|temperature|forecast|rain(ing|y)?|umbrella|sunny|humid(ity)?|hot|cold|warm)\b"


def home(path=CONFIG):
    """(home city or None, the words the speech model may hear instead of it)."""
    try:
        with open(path) as f:
            c = json.load(f)
        return (str(c.get("city") or "").strip() or None), [str(x).lower() for x in c.get("sounds_like") or []]
    except (OSError, ValueError, AttributeError, TypeError):
        return None, []
''')
sub(w, r'''    city = parse_city(text)
    lat = lon = None
    if not city:
        city = last_city
    if not city:
        city, lat, lon = default_city(config)
    if not city:
        return NO_CITY, None
    try:
        if lat is None or lon is None:
            hit = lookup(city, timeout, get)
            if hit is None:''', r'''    city = parse_city(text)
    lat = lon = None
    home_city, alias = home(config)
    if city and home_city and city in alias:
        city = home_city
    elif city:
        city = SOUNDS.get(city, city)
    if not city and not (home_city and re.search(ASKED, (text or "").lower())):
        city = last_city                 # a follow-up ("what about tomorrow"): the place of the last answer
    # (a NEW weather question without a place gets the home city, not the last one)
    if not city:
        city, lat, lon = default_city(config)
    if not city:
        return NO_CITY, None
    try:
        if lat is None or lon is None:
            hit = lookup(city, timeout, get)
            if hit is None and home_city and city.lower() != home_city.lower():
                city, hit = home_city, lookup(home_city, timeout, get)   # an unknown word: answer for the home city
            if hit is None:''')

b = "src/buddy/buddy.py"
sub(b, r'''^(ok(ay)? )?(by|buy)( by| bye| buy)?( buddy| body)?$")''',
    r'''^(ok(ay)? |oh )?(by|buy|boy)( by| bye| buy)?( buddy| body| boy)?$")''')
print("patched")
