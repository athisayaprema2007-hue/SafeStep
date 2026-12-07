#!/usr/bin/env python3
"""Queue one FIXED phrase into the running demo's Speaker at STATUS priority (below all warnings), in the
STANDARD (espeak) voice. For sound checks. usage: say_ctl.py "This is a SafeStep sound check."
For the buddy's natural voice use: buddy_ctl.py say "text" """
import json
import socket
import sys

text = " ".join(sys.argv[1:]).strip() or "This is a SafeStep sound check."
s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
try:
    s.sendto(json.dumps({"text": text, "prio": "status", "max_age": 10}).encode(), "/tmp/safestep/say.sock")
    print("queued:", text)
except OSError as e:
    sys.exit(f"demo with --buddy not running ({e})")
