#!/usr/bin/env python3
"""Offline check of the 'about' answers. usage: check_run3.py BUILD_OR_SRC"""
import os
import sys

B = os.path.realpath(sys.argv[1])
sys.path.insert(0, B)
sys.path.insert(0, os.path.join(B, "buddy"))
import responders as R  # noqa: E402

X = ("weather", "find", "guide")
bad = 0
for text, want, topic in [
        ("introduce yourself to me", "about", "buddy"), ("who are you", "about", "buddy"),
        ("what is your name", "about", "buddy"), ("are you an ai", "about", "buddy"),
        ("what is safe step", "about", "safestep"), ("what is save step", "about", "safestep"),
        ("tell me about safe steps", "about", "safestep"), ("what is this project", "about", "safestep"),
        ("how does it work", "about", "safestep"), ("what can you do", "about", "abilities"),
        ("is it safe to step forward", "safety", None), ("can i step forward", "chat", None),
        ("what is in front of me", "scene", None), ("do you see a chair", "find", None),
        ("what is the weather", "weather", None), ("tell me a joke", "chat", None),
        ("what is my name", "name", None), ("how far is it", "safety", None)]:
    got = R.classify(text, None, 1e9, X)
    gt = R.about_topic(text) if got == "about" else None
    good = got == want and gt == topic
    bad += not good
    print(("PASS " if good else "FAIL ") + f"{text!r} -> {got} {gt or ''}" + ("" if good else f" (want {want} {topic})"))
ok = R.classify("introduce yourself", None, 1e9) != "about"
bad += not ok
print(("PASS " if ok else "FAIL ") + "without conversation mode the routing is unchanged")
for k, v in R.ABOUT_TEXT.items():
    print(k, len(v.split()), "words")
print("FAILED" if bad else "ALL PASSED", bad)
