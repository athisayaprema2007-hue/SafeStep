#!/usr/bin/env python3
"""Offline check of the conversation rework (no audio, no network). usage: check_run5.py BUILD_OR_SRC"""
import os
import sys

B = os.path.realpath(sys.argv[1])
sys.path.insert(0, B)
sys.path.insert(0, os.path.join(B, "buddy"))
import buddy as BD            # noqa: E402
from session import Session   # noqa: E402

bad = 0


def ok(tag, got, want):
    global bad
    good = got == want
    bad += not good
    print(("PASS " if good else "FAIL ") + tag + (f": got {got!r}, want {want!r}" if not good else f": {got!r}"))


X = ("weather", "find", "guide")
s = Session(max_turns=6)
for text, want in [
        ("introduce yourself", "chat"), ("what is safe step", "chat"), ("is it safe to cross the road", "chat"),
        ("how far is the moon", "chat"), ("what is the status of my order", "chat"), ("can you explain it", "chat"),
        ("say that again", "chat"), ("what is my name", "chat"), ("how do i make tea", "chat"),
        ("which way is north", "chat"), ("tell me a joke", "chat"), ("i feel sad today", "chat"),
        ("what is in front of me", "scene"), ("do you see a chair", "find"), ("can you guide me", "guide"),
        ("what is the weather in mumbai", "weather"), ("stop", "stop")]:
    s2 = Session(max_turns=6)
    ok(f"route {text!r}", BD.converse_route(text, s2, X), want)

A = "Obstacle on your left. Please pause."
ok("echo only", BD.strip_echo("obstacle on your left please pause", A), "")
ok("echo misheard", BD.strip_echo("obstacle a head please pause", "Obstacle ahead. Please pause."), "")
ok("echo fragment", BD.strip_echo("please pause", A), "")
ok("question + echo", BD.strip_echo("what is the capital obstacle on your left please pause of france", A),
   "what is the capital of france")
ok("question during alert", BD.strip_echo("tell me about the moon landing", A), "tell me about the moon landing")
ok("bye during alert", BD.strip_echo("bye please pause", A), "bye")
ok("wake during alert", BD.strip_echo("hey buddy on your left", A), "hey buddy")
ok("no alert text", BD.strip_echo("how are you today", ""), "how are you today")
import safety  # noqa: E402
ok("prompt has the facts", "Jetson Orin Nano" in safety.SYSTEM_PROMPT_CONVERSE, True)
ok("sorry line", BD.SORRY, "Sorry, I didn't catch that. Can you repeat?")
print("FAILED" if bad else "ALL PASSED", bad)
