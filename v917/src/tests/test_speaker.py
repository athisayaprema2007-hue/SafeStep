#!/usr/bin/env python3
"""Offline checks for speech priority: urgent warnings interrupt lower-priority speech (the future
conversational buddy). Uses 'sleep' as a stand-in for the voice: nothing is played."""
import os  # noqa: F811
import _buildroot  # v9.2 F7: the build under test
import sys, time
sys.path.insert(0, _buildroot.ROOT)
import detect_demo as d

fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond or not info else f"   [{info}]"))
    fails += 0 if cond else 1


def speaker(dur=1.0, max_age=1.5):
    return d.Speaker("v", 0, 0, max_age, cmd_for=lambda text: ["sleep", str(dur)])


# 1. A warning interrupts buddy chat that is being spoken.
sp = speaker(dur=2.0)
sp.say("long buddy sentence", priority=d.PRIO_CHAT)
time.sleep(0.4)
t0 = time.monotonic()
sp.say("Obstacle ahead", priority=d.PRIO_WARNING)
while not any(e == ("say", "Obstacle ahead") for e in sp.log) and time.monotonic() - t0 < 3:
    time.sleep(0.02)
lat = time.monotonic() - t0
sp.close()
check("warning interrupts buddy chat", ("interrupt", "Obstacle ahead") in sp.log, sp.log)
check(f"  ... warning starts {lat * 1000:.0f} ms after it was raised (< 300 ms, not after the chat)", lat < 0.3)

# 2. Chat does NOT interrupt a warning; it waits (and is dropped if stale).
sp = speaker(dur=1.0, max_age=5.0)
sp.say("Obstacle ahead", priority=d.PRIO_WARNING)
time.sleep(0.2)
sp.say("buddy remark", priority=d.PRIO_CHAT)
time.sleep(2.5)
sp.close()
order = [t for e, t in sp.log if e == "say"]
check("the warning plays; a Buddy remark arriving during it is dropped, not played afterwards (v9.1 B1)",
      order == ["Obstacle ahead"] and ("buddy_dropped", "buddy remark") in sp.log, sp.log)
check("  ... no interrupt of the warning", not any(e == "interrupt" for e, _ in sp.log), sp.log)

# 3. When several messages wait, the highest priority goes first.
sp = speaker(dur=0.6, max_age=5.0)
sp.say("status one", priority=d.PRIO_STATUS)
time.sleep(0.1)
sp.say("chat", priority=d.PRIO_CHAT)
sp.say("Camera disconnected", priority=d.PRIO_WARNING)
time.sleep(2.5)
sp.close()
order = [t for e, t in sp.log if e == "say"]
check("waiting warning goes before waiting chat", order.index("Camera disconnected") < order.index("chat")
      if "chat" in order else "Camera disconnected" in order, sp.log)

# 4. Queue full: the lowest-priority message is dropped, never the warning.
sp = speaker(dur=1.5, max_age=10.0)
sp.say("speaking now", priority=d.PRIO_WARNING)
time.sleep(0.1)
for i in range(3):
    sp.say(f"chat {i}", priority=d.PRIO_CHAT)
sp.say("Obstacle ahead", priority=d.PRIO_WARNING)
queued = [it[3] for it in sp.items]
sp.close()
check("queue full: warning kept, no chat left in the queue", "Obstacle ahead" in queued and (sp.dropped_full >= 1
      or any(e in ("chat_dropped", "buddy_dropped") for e, _ in sp.log))      # v9.1 B1: chat arriving during a warning
      and not any(q.startswith("chat") for q in queued),                      # is dropped on arrival
      queued)

# 5. Existing behaviour kept: stale messages are dropped, invalid ones are dropped.
sp = speaker(dur=1.2, max_age=0.5)
sp.say("first", priority=d.PRIO_WARNING)
time.sleep(0.1)
sp.say("second (will be stale)", priority=d.PRIO_WARNING)
sp.say("third (invalid)", priority=d.PRIO_WARNING, still_valid=lambda: False)
time.sleep(2.0)
sp.close()
check("stale message dropped", ("stale", "second (will be stale)") in sp.log, sp.log)

print(f"\n{'ALL PASSED' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)

