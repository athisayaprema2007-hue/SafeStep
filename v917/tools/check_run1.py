#!/usr/bin/env python3
"""Offline check of the 25 Nov fixes (no network, no audio). usage: check_run1.py BUILD_OR_SRC"""
import json
import os
import sys
import tempfile

B = os.path.realpath(sys.argv[1])
sys.path.insert(0, B)
sys.path.insert(0, os.path.join(B, "buddy"))
import responders as R  # noqa: E402
import weather as W     # noqa: E402

bad = 0


def ok(tag, got, want):
    global bad
    good = got == want
    bad += not good
    print(("PASS " if good else "FAIL ") + tag + (f": got {got!r}, want {want!r}" if not good else f": {got!r}"))


X = ("weather", "find", "guide")
ok("joke+explain after weather", R.classify("can you tell me a joke london explain it", "weather", 5.0, X), "chat")
ok("explain after chat", R.classify("can you explain it", "chat", 5.0, X), "chat")
ok("explain after weather", R.classify("can you explain it", "weather", 5.0, X), "simpler")
ok("tomorrow follow-up", R.classify("what about tomorrow", "weather", 5.0, X), "weather")
ok("long sentence is no follow-up", R.classify("what about telling me something nice about my day today", "weather",
                                               5.0, X), "chat")
ok("whether", R.classify("whether in channel", None, 1e9, X), "weather")
ok("no extra: unchanged", R.classify("can you tell me a joke and explain it", None, 1e9), "simpler")

cfg = os.path.join(tempfile.mkdtemp(), "w.json")
json.dump({"city": "Chennai", "sounds_like": ["china", "channel"]}, open(cfg, "w"))
asked = []


def get(url, params, timeout):
    if "geocoding" in url:
        asked.append(params["name"])
        known = {"chennai": 13.08, "delhi": 28.6, "mumbai": 19.07}
        k = params["name"].lower()
        return {"results": [{"name": params["name"].title(), "latitude": known[k], "longitude": 80.0}]} \
            if k in known else {}
    return {"current": {"temperature_2m": 29, "weather_code": 0},
            "daily": {"weather_code": [0, 3], "temperature_2m_max": [31, 30], "temperature_2m_min": [24, 23],
                      "precipitation_probability_max": [10, 40]}}


W._geo_cache.clear()
ok("channel -> Chennai", W.answer("what is the weather in channel", "delhi", get=get, config=cfg)[1], "Chennai")
ok("china -> Chennai (home alias)", W.answer("how is the weather in china today", "delhi", get=get, config=cfg)[1],
   "Chennai")
ok("no place, new question -> home", W.answer("what is the weather", "delhi", get=get, config=cfg)[1], "Chennai")
ok("follow-up keeps last city", W.answer("what about tomorrow", "delhi", get=get, config=cfg)[1], "delhi")
ok("named city kept", W.answer("what is the weather in mumbai", "delhi", get=get, config=cfg)[1], "mumbai")
ok("unknown word -> home", W.answer("what is the weather in co ember tour", None, get=get, config=cfg)[1], "Chennai")
ok("no config, no city", W.answer("what is the weather", None, get=get, config="/nonexistent")[0], W.NO_CITY)
ok("no config: channel still Chennai", W.answer("weather in channel", None, get=get, config="/nonexistent")[1],
   "chennai")

st = {"t_mono": 100.0, "objects": [{"name": None, "pos": "ahead", "in_path": True}] * 3
      + [{"name": "person", "pos": "ahead", "in_path": True}, {"name": None, "pos": "left"}]}
print(R.scene_description(st, 100.0))
print(R.scene_description({"t_mono": 100.0, "objects": [{"name": None, "pos": "ahead"}]}, 100.0))
print(R.scene_description({"t_mono": 100.0, "objects": [{"name": "chair", "pos": "left"}, {"name": "tv", "pos": "right"}]},
                          100.0))
try:
    import buddy as BD
    for t in ("by", "oh boy", "bye", "okay bye", "by buddy", "goodbye buddy"):
        ok(f"bye {t!r}", BD.converse_step(True, t, 1.0)[1], "sleep")
    ok("boy in a question", BD.converse_step(True, "is there a boy in front", 1.0)[1], "ask")
except ImportError as e:
    print("buddy import skipped here:", e)
print("FAILED" if bad else "ALL PASSED", bad)
