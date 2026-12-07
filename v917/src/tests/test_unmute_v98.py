#!/usr/bin/env python3
"""Cases for the speech failure found live on v9.7 (2026-11-15, round B): a hazard decided while the voice was off is not
spoken after unmute if its track is in the revival cache at the unmute instant. Synthetic proposals and timestamps only;
no camera, GPU model, microphone, player or sound.
Run against any build:  SAFESTEP_BUILD=<build folder> python3 test_unmute_v98.py     (v9.7 FAILS U1 and U2)"""
import _buildroot as B

B.use()
import hazard_layer as hl  # noqa: E402

fails = 0
BOX = [590, 332, 694, 440]


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{str(info)[:460]}]"), flush=True)
    fails += 0 if cond else 1


def attempt(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        check(name, False, f"{type(e).__name__}: {e}")


def run(steps, present, voice, hook=None):
    """5 depth maps per second. present(i) -> is the object seen on map i; voice(i) -> can the voice speak.
    As in the main loop, set_speech is called every frame before update. hook(h, i, ev) delivers speech reports."""
    h = hl.HazardShadow(1280, 720)
    ev, notes = [], []
    for i in range(steps):
        now = 100.0 + i * 0.2
        h.set_speech(True, bool(voice(i)), now)
        if hook:
            hook(h, i, ev)
        props = [dict(box=BOX, z=3.4, in_path=True)] if present(i) else []
        for d in h.update(now, (0, 0), (0, 0), [], None, dict(seq=i, t_cap=now - .01, shift=(0, 0), props=props, info={}), "ok"):
            ev.append(dict(i=i, kind=d["kind"], pid=d["ptrack"], aid=d.get("attempt"), delivery=d.get("delivery")))
        notes.append((i, len(h.tracks), len(h.dead)))
    return h, ev, notes


def report(h, e, status):
    if e["aid"] is not None:
        h.ack(e["pid"], status, e["aid"])
    else:
        h.ack(e["pid"], status)


def spoken(ev, after=-1):
    return [e for e in ev if e["delivery"] == "pending" and e["i"] > after]


def away(i):
    """Seen, away for 8 maps (the track dies and waits in the revival cache), back from map 18."""
    return not (10 <= i <= 17)


def cases():
    h, ev, notes = run(45, away, lambda i: i >= 16)         # muted from the start; voice back at map 16
    in_cache = notes[16][1] == 0 and notes[16][2] >= 1
    check("U1 decided while muted, track in the revival cache at the unmute instant, comes back 0.4 s later -> spoken",
          in_cache and h.ids["revived"] >= 1 and len(spoken(ev, after=15)) >= 1,
          (ev, "tracks/dead at unmute:", notes[16], h.ids))

    def mute_cut(h, i, ev):                                 # round B: the warning is stopped by mute 1.21 s in
        first = next((e for e in ev if e["delivery"] == "pending"), None)
        if first and i == first["i"] + 1:
            report(h, first, "started")
        if first and i == 6:
            report(h, first, "cut:1.21:1.30")
    # voice on at first (warning starts), muted on maps 6-15, on again from map 16; the object is away on maps 11-17
    h, ev, notes = run(45, lambda i: not (11 <= i <= 17), lambda i: i < 6 or i >= 16, mute_cut)
    check("U2 the live sequence: warning cut by mute after 1.21 s (not delivered), decided again unspoken while muted, "
          "track in the cache at unmute, back 0.4 s later -> the warning is spoken again",
          h.n.get("undelivered") == 1 and any(str(e["delivery"]).startswith("unspoken") for e in ev)
          and len(spoken(ev, after=15)) >= 1, (ev, h.n, notes[16]))

    h, ev, notes = run(45, lambda i: True, lambda i: i >= 16)
    check("U3 control: decided while muted, track LIVE at unmute -> spoken (as before)", len(spoken(ev, after=15)) == 1, ev)

    h, ev, notes = run(45, away, lambda i: False)
    check("U4 control: the voice never comes back -> nothing is marked spoken, no error", not spoken(ev)
          and h.n["errors"] == 0, (ev, h.n))

    h, ev, notes = run(45, lambda i: i < 10, lambda i: i >= 16)
    check("U5 control: the object does not come back after the unmute -> nothing is said, no error", not spoken(ev)
          and h.n["errors"] == 0, (ev, h.n))

    def delivered(h, i, ev):
        first = next((e for e in ev if e["delivery"] == "pending"), None)
        if first and i == first["i"] + 1:
            report(h, first, "completed")
    # voice on, warning delivered; then muted on maps 6-15 while the object is away 10-17; voice back at 16; object back at 18
    h, ev, notes = run(45, away, lambda i: i < 6 or i >= 16, delivered)
    check("U6 control: a warning that WAS delivered, track in the cache during a later mute/unmute -> revived, no repeat",
          len(spoken(ev)) == 1 and h.ids["revived"] >= 1, (ev, h.ids))


attempt("U cases could not run on this build", cases)
B.finish(fails)
