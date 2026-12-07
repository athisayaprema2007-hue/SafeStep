"""SafeStep buddy v9.17: weather answers (owner 2026-11-25).

Uses Open-Meteo (free, no account, no key). Only a place name or its coordinates are sent; nothing about the user.
Needs internet on the Jetson (for example a phone hotspot). Without it Buddy says so; nothing else is affected.
The place comes from the question ("weather in <place>"), else from ~/safestep/config/buddy_weather.json
({"city": "..."}), else Buddy asks for it.
"""
import json
import os
import re
import urllib.parse
import urllib.request

CONFIG = os.path.expanduser("~/safestep/config/buddy_weather.json")
GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
WX_URL = "https://api.open-meteo.com/v1/forecast"
NO_NET = "I can't reach the internet right now, so I can't check the weather."
NO_CITY = "Which city? Ask me like this: what is the weather in, and then the city."

CODES = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "cloudy", 45: "foggy", 48: "foggy",
         51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
         61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
         71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
         80: "light showers", 81: "showers", 82: "heavy showers", 85: "snow showers", 86: "snow showers",
         95: "a thunderstorm", 96: "a thunderstorm with hail", 99: "a thunderstorm with hail"}
STOP = {"today", "tomorrow", "tonight", "now", "please", "right", "like", "outside", "here", "the", "this", "week"}
_geo_cache = {}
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


def default_city(path=CONFIG):
    try:
        with open(path) as f:
            c = json.load(f)
        return (str(c.get("city") or "").strip() or None), c.get("lat"), c.get("lon")
    except (OSError, ValueError, AttributeError):
        return None, None, None


def parse_city(text):
    """'what is the weather in new delhi tomorrow' -> 'new delhi'; None when no place is named."""
    m = re.search(r"\b(?:in|at|for)\s+([a-z][a-z .'-]{1,40})$", re.sub(r"[?!.,]", "", (text or "").lower()).strip())
    if not m:
        m = re.search(r"\b(?:in|at|for)\s+([a-z][a-z .'-]{1,40}?)\s+(?:today|tomorrow|tonight|now|right now)\b",
                      (text or "").lower())
    if not m:
        return None
    words = [w for w in m.group(1).split() if w not in STOP]
    return " ".join(words) or None


def _get(url, params, timeout):
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params),
                                 headers={"User-Agent": "weather-client"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def lookup(city, timeout=6.0, get=_get):
    """-> (name, lat, lon) or None when the place is not found. Raises OSError-like errors without internet."""
    key = city.lower().strip()
    if key in _geo_cache:
        return _geo_cache[key]
    d = get(GEO_URL, {"name": city, "count": 1, "language": "en", "format": "json"}, timeout)
    res = (d.get("results") or [None])[0]
    out = None if not res else (res.get("name") or city.title(), res["latitude"], res["longitude"])
    _geo_cache[key] = out
    return out


def fetch(lat, lon, timeout=6.0, get=_get):
    return get(WX_URL, {"latitude": f"{float(lat):.3f}", "longitude": f"{float(lon):.3f}",
                        "current": "temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m",
                        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                        "forecast_days": 2, "timezone": "auto"}, timeout)


def sentence(name, d, tomorrow=False):
    """Two short spoken sentences from an Open-Meteo reply."""
    cur, day = d.get("current") or {}, d.get("daily") or {}

    def at(key, i):
        v = day.get(key) or []
        return v[i] if len(v) > i and v[i] is not None else None

    def sky(code):
        return CODES.get(int(code), "mixed weather") if code is not None else "unknown weather"

    i = 1 if tomorrow else 0
    hi, lo, pr = at("temperature_2m_max", i), at("temperature_2m_min", i), at("precipitation_probability_max", i)
    span = (f"a high of {round(hi)} and a low of {round(lo)} degrees" if hi is not None and lo is not None else "")
    rain = f"{round(pr)} percent chance of rain" if pr is not None else ""
    if tomorrow:
        parts = [p for p in (sky(at("weather_code", 1)), span, rain) if p]
        return f"Tomorrow in {name}: " + ", ".join(parts) + "."
    t = cur.get("temperature_2m")
    first = (f"In {name} it is {round(t)} degrees and {sky(cur.get('weather_code'))}." if t is not None
             else f"In {name} the sky is {sky(cur.get('weather_code'))}.")
    second = ", ".join(p for p in (("Today: " + span) if span else "", rain) if p)
    return first + (" " + second[0].upper() + second[1:] + "." if second else "")


def answer(text, last_city=None, timeout=6.0, get=_get, config=CONFIG):
    """-> (spoken answer, city used or None). Never raises."""
    tomorrow = bool(re.search(r"\btomorrow\b", (text or "").lower()))
    city = parse_city(text)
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
            if hit is None:
                return f"I couldn't find a place called {city}. Please say the city again.", None
            name, lat, lon = hit
        else:
            name = city
        return sentence(name, fetch(lat, lon, timeout, get), tomorrow), city
    except Exception:  # noqa: BLE001   no network, time-out, bad reply: all mean "cannot check now"
        return NO_NET, city
