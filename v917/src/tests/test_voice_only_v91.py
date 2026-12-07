#!/usr/bin/env python3
"""v9.1 B2: Buddy's voice only ('echo'/'sleep' stand in for players; no sound).
V1 a rendered phrase plays from its file      V2 an unrendered obstacle warning plays the generic rendered phrase
V3 an unrendered status message is NOT spoken in the old voice (dropped after the wait, logged)
V4 every fixed phrase of v9.1 is rendered on disk"""
import _buildroot  # noqa: F401  v9.3 R4: provenance in this test's log
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import detect_demo as d  # noqa: E402
import voice_cache  # noqa: E402

fails, cmds = 0, []


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{info}]"))
    fails += 0 if cond else 1


REAL = d.subprocess.Popen


def spy(cmd, **k):
    cmds.append(list(cmd))
    return REAL(["sleep", "0.2"], **k)


d.subprocess.Popen = spy
sp = d.Speaker("v", 0, 0, 5.0, cmd_for=lambda text: ["spd-say", text])
sp.wav_for = voice_cache.cached
sp.wav_peek = voice_cache.cached
sp.say("Obstacle on your left. Please pause.", priority=d.PRIO_WARNING, protect_s=1.3)
time.sleep(0.6)
sp.say("Possible unicorn ahead. Please pause.", priority=d.PRIO_WARNING, protect_s=1.3)
time.sleep(0.6)
sp.say("A status sentence that was never rendered.", priority=d.PRIO_STATUS)
time.sleep(7.0)
sp.close()
d.subprocess.Popen = REAL
check("V1 rendered phrase played from its Buddy-voice file",
      cmds and cmds[0] == ["paplay", voice_cache.cached("Obstacle on your left. Please pause.")], cmds[:1])
check("V2 unrendered obstacle warning -> generic Buddy-voice phrase, at once",
      len(cmds) > 1 and cmds[1] == ["paplay", voice_cache.cached("Obstacle ahead. Please pause.")], cmds[1:2])
check("V3 unrendered status message not spoken in the old voice",
      ("no_buddy_audio", "A status sentence that was never rendered.") in sp.log and not any(c[0] == "spd-say" and c[1:] != ["-C"] for c in cmds),
      (cmds, sp.log))
missing = [p for p in voice_cache.phrases(d.COCO[:80], "Warning,") if not voice_cache.cached(p)]
check(f"V4 all fixed phrases rendered ({len(voice_cache.phrases(d.COCO[:80], 'Warning,'))})", not missing, missing[:3])
print("ALL PASSED" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
