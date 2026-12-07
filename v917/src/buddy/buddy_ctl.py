#!/usr/bin/env python3
"""Send a buddy event from a shell (same as the demo window keys).
usage: buddy_ctl.py talk | repeat | repeat_reply | simpler | status | scene | stop | forget | delete-recordings | chat "text"
repeat = the last warning (key r); repeat_reply = Buddy's last answer; delete-recordings = saved questions + log text.
'chat "text"' sends typed text to the conversation path (for testing without a microphone)."""
import json
import socket
import sys
import time

path = "/tmp/safestep/buddy.sock"
if len(sys.argv) < 2 or sys.argv[1] not in ("talk", "repeat", "repeat_reply", "simpler", "status", "scene", "stop", "forget",
                                                "delete-recordings", "chat", "say", "wake", "sleep", "ask", "fast", "slow", "micoff", "micon"):   # v9.17: wake|sleep
    sys.exit(__doc__)
ev = {"event": "ptt"} if sys.argv[1] == "talk" else {"event": "cmd", "name": sys.argv[1]}
if sys.argv[1] in ("chat", "say", "ask"):
    ev["text"] = " ".join(sys.argv[2:])
ev["t"] = time.monotonic()
s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
try:
    s.sendto(json.dumps(ev).encode(), path)
    print("sent", ev["event"], ev.get("name", ""))
except OSError as e:
    sys.exit(f"buddy not running ({e})")
