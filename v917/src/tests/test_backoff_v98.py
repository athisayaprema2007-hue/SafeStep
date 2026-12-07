#!/usr/bin/env python3
"""Cases for the 10 s delay seen live on v9.7 (2026-11-15, round B): the existing filter's warning came 10.4 s after
unmute, because withdrawals caused by MUTE counted towards "3 undelivered attempts -> wait 10 s".
The real ObstacleFilter with synthetic detections and timestamps; no camera, GPU inference, player or sound.
(It imports detect_demo.py, so it needs the Jetson's Python packages.)
Run against any build:  SAFESTEP_BUILD=<build folder> python3 test_backoff_v98.py     (v9.7 FAILS M1 and M3)"""
import _buildroot as B

B.use()
d = B.load("demo", "detect_demo.py")
fails = 0
W, H = 1280, 720
P = d.COCO.index("person")
DET = [(520, 120, 800, 719, P, 0.9)]


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{str(info)[:460]}]"), flush=True)
    fails += 0 if cond else 1


def attempt(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        check(name, False, f"{type(e).__name__}: {e}")


class Sim:
    def __init__(self):
        self.f = d.ObstacleFilter(d.Corridor("0.30,0.70,0.42,0.58,0.45", W, H), min_gap=0.0)
        self.t, self.al = 100.0, []

    def feed(self, seconds):
        """The object stays in the path; every alert the filter gives is noted with its time."""
        for _ in range(int(seconds / 0.04)):
            a = self.f.update(DET, self.t)
            self.t += 0.04
            if a:
                self.al.append((round(self.t - 100.0, 2), a.id))

    def report(self, status, voice_off):
        """The speech report for the latest alert, as the main loop passes it (with the voice state on v9.8)."""
        try:
            return self.f.delivery(self.al[-1][1], status, self.t, voice_off=voice_off)
        except TypeError:                                    # a build without the parameter
            return self.f.delivery(self.al[-1][1], status, self.t)

    def next_alert_within(self, seconds):
        n, t0 = len(self.al), self.t
        self.feed(seconds)
        return round(self.al[n][0] - (t0 - 100.0), 2) if len(self.al) > n else None


def live_sequence():
    """Round B: alerted while muted -> voice back -> alerted, queue cleared by mute -> alerted while muted -> voice back."""
    s = Sim()
    s.feed(1.0)
    s.report("dropped:muted", True)                          # alerted while the voice was off
    s.feed(1.0)
    s.f.reevaluate_unspoken(s.t)                             # the voice is back (1st withdrawal)
    s.feed(1.5)
    s.report("dropped:cleared", True)                        # muted while it was queued (2nd withdrawal)
    s.feed(1.0)
    s.report("dropped:muted", True)                          # alerted again while muted
    s.feed(1.0)
    s.f.reevaluate_unspoken(s.t)                             # the voice is back (3rd withdrawal)
    return s, s.next_alert_within(12.0)


def cases():
    s, wait = live_sequence()
    check("M1 the live sequence (three withdrawals, all because the voice was off): after the voice returns the "
          "object is alerted again within 1.5 s, not after the 10 s wait", wait is not None and wait <= 1.5, (wait, s.al))

    s = Sim()
    s.feed(1.0)
    for _ in range(3):
        s.report("failed:exit1:0.1", False)                  # the player really failed, three times
        last = s.next_alert_within(12.0)
    check("M2 control: three real playback failures -> the next alert waits about 10 s (back-off unchanged)",
          last is not None and last >= 9.0, (last, s.al))

    s = Sim()
    s.feed(1.0)
    s.report("dropped:muted", True)
    s.feed(1.0)
    s.f.reevaluate_unspoken(s.t)                             # one withdrawal because the voice was off
    w0 = s.next_alert_within(3.0)
    s.report("dropped:cleared", True)                        # a second one
    w1 = s.next_alert_within(3.0)
    s.report("failed:exit1:0.1", False)                      # then two real failures: the count is 2, no wait yet
    w2 = s.next_alert_within(3.0)
    s.report("failed:exit1:0.1", False)
    w3 = s.next_alert_within(3.0)
    s.report("failed:exit1:0.1", False)                      # the third real failure: now it waits
    w4 = s.next_alert_within(12.0)
    check("M3 only real failures are counted: two voice-off withdrawals and two failures give no wait; the third "
          "real failure does", all(w is not None and w <= 1.5 for w in (w0, w1, w2, w3)) and w4 is not None and w4 >= 9.0,
          (w0, w1, w2, w3, w4))

    s = Sim()
    s.feed(1.0)
    s.report("started", False)
    s.report("completed", False)
    w = s.next_alert_within(4.0)
    check("M4 control: a delivered warning is not repeated", w is None, (w, s.al))

    src = open(B.ROOT + "/detect_demo.py").read()
    i = src.find("a_res = flt.delivery(")
    # v9.9: the expectation was "passes the speaker's current state". The review of v9.8 showed that is the wrong
    # source (it is the state when the report is READ). Now: the call does not look at the speaker at all.
    j = src.find("\n", i)
    check("M5 (mechanism changed in v9.9) the main loop does not classify a report from the speaker's current state",
          i >= 0 and "speaker." not in src[i:src.find("\n", j + 1)], src[i:i + 200])


attempt("M cases could not run on this build", cases)
B.finish(fails)
