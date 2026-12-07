#!/usr/bin/env python3
"""Run the RC demo's REAL main() on OLDER SAVED frames (no camera, no window, no voice) to exercise every live-loop code
path: proposals process, hazard layer, gated speech path (--hazard-speak with a muted/no-voice speaker), buddy state,
overlay, logging, shutdown. Saved footage only: cv2.VideoCapture is replaced by a reader of a recording folder.
  main_harness.py REC_DIR FROM_INDEX COUNT [extra demo args...]"""
import os
import signal
import sys
import time

import cv2

# v9.4: the build this harness sits in.  v9.14 T: or the build named in SAFESTEP_BUILD (as every test does), so the
# launch check can run an EARLIER build's real launch arguments with this harness for the "before" record.
RC = os.path.realpath(os.path.expanduser(os.environ.get("SAFESTEP_BUILD")
                                         or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, RC)
rec, start, count = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
extra = sys.argv[4:]


class SavedFrames:
    """Stands in for the camera: serves saved JPEGs at about 15 fps, then reports 'no frame' (camera lost)."""

    def __init__(self, *a, **k):
        self.i, self.end, self.t0 = start, start + count, time.monotonic()

    def isOpened(self):
        return True

    def read(self):
        due = self.t0 + (self.i - start) / 15.0
        while time.monotonic() < due:
            time.sleep(0.002)
        if self.i >= self.end:                 # end of the clip: stop the demo the way the supervisor does
            if not getattr(self, "sent", False):
                os.kill(os.getpid(), signal.SIGTERM)
                self.sent = True
            return True, self.last
        f = cv2.imread(os.path.join(rec, f"{self.i:06d}.jpg"))
        if f is not None:
            self.last = f
        self.i += 1
        return (f is not None), f

    def release(self):
        pass

    def set(self, *a):
        return True

    def get(self, *a):
        return 15.0


cv2.VideoCapture = SavedFrames
cv2.namedWindow = lambda *a, **k: None
cv2.setWindowProperty = lambda *a, **k: None
cv2.imshow = lambda *a, **k: None
cv2.waitKey = lambda *a, **k: -1
cv2.destroyAllWindows = lambda *a, **k: None
import detect_demo  # noqa: E402

sys.argv = ["detect_demo.py", "--floor", "--depth", "--depth-log", "--prio-shadow", "--proposals", "--hazard-shadow",
            "--no-voice", "--start-muted", "--snapshots", "", "--heartbeat-file", "/tmp/harness_heartbeat.json",
            "--speaking-file", "", "--buddy", "--hazard-speak"] + extra
if os.environ.get("SAFESTEP_HARNESS_EXACT_ARGS") == "1":
    # v9.14 T: run main() with EXACTLY the arguments given (the supervisor's own demo command), nothing added.
    # The camera and the window are still the stand-ins above; nothing else is replaced.
    sys.argv = ["detect_demo.py"] + extra
try:
    detect_demo.main()
except KeyboardInterrupt:
    print("harness: clip ended", flush=True)
