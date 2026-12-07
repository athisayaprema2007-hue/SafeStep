#!/usr/bin/env python3
"""v9.1 B1: Buddy messages never play automatically after a warning ('sleep' stands in for the voice; no sound).
B1a a queued Buddy command reply (status priority, own audio file) is cancelled by a warning
B1b a Buddy reply arriving WHILE a warning plays is dropped
B1c SafeStep's own status message (no audio file) queued behind a warning still plays
B1d with no warning, a Buddy reply plays normally"""
import _buildroot  # noqa: F401  v9.3 R4: provenance in this test's log
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import detect_demo as d  # noqa: E402

fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{info}]"))
    fails += 0 if cond else 1


def speaker(dur=1.0):
    return d.Speaker("v", 0, 0, 5.0, cmd_for=lambda text: ["sleep", str(dur)])


said = lambda sp, t: ("say", t) in sp.log  # noqa: E731

sp = speaker()
sp.say("buddy first", priority=d.PRIO_STATUS, audio_file="/nonexistent.wav", max_age=10)
time.sleep(0.2)
sp.say("buddy second", priority=d.PRIO_STATUS, audio_file="/nonexistent.wav", max_age=10)
time.sleep(0.2)
sp.say("Obstacle ahead. Please pause.", priority=d.PRIO_WARNING, protect_s=1.3)
time.sleep(0.3)
sp.say("buddy late", priority=d.PRIO_STATUS, audio_file="/nonexistent.wav", max_age=10)
sp.say("Camera working again", priority=d.PRIO_STATUS)
time.sleep(3.0)
sp.close()
check("B1a queued Buddy reply cancelled by the warning", not said(sp, "buddy second"), sp.log)
check("B1b Buddy reply arriving during the warning dropped", not said(sp, "buddy late") and ("buddy_dropped", "buddy late") in sp.log, sp.log)
check("B1c SafeStep's own status message still plays after the warning", said(sp, "Camera working again"), sp.log)
check("    the warning itself played", said(sp, "Obstacle ahead. Please pause."), sp.log)

sp = speaker(0.3)
sp.say("buddy alone", priority=d.PRIO_STATUS, audio_file="/nonexistent.wav", max_age=10)
time.sleep(1.0)
sp.close()
check("B1d Buddy reply plays when no warning is around", said(sp, "buddy alone"), sp.log)
print("ALL PASSED" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
