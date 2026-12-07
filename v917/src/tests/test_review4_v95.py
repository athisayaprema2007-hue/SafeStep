#!/usr/bin/env python3
"""Regression cases for the independent review of v9.4 (2026-11-15). No camera, GPU model, microphone or sound: synthetic
proposals and timestamps; the two Speaker cases use silent stand-in players (a sleeping Python process / a missing path).
Run against any build:  SAFESTEP_BUILD=<build folder> python3 test_review4_v95.py     (v9.4 FAILS the non-controls)
A  each speech request of the hazard layer is its own delivery attempt: a report settles only its own attempt
G  coverage inherited from a just-warned region is tied to that region's delivery and taken back when it fails"""
import sys
import time

import _buildroot as B

B.use()
import hazard_layer as hl  # noqa: E402

fails = 0
BOX = [580, 350, 700, 470]
BIG, SMALL, SMALL2 = [400, 300, 800, 650], [450, 350, 560, 460], [640, 350, 750, 460]


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{str(info)[:420]}]"), flush=True)
    fails += 0 if cond else 1


def attempt(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        check(name, False, f"{type(e).__name__}: {e}")


def run(steps, props_fn, hook=None):
    """One HazardShadow with new-layer speech on, 5 depth maps per second of synthetic time. hook(h, i, now, ev) runs
    BEFORE the update of step i (that is when speech reports arrive). -> (layer, events)."""
    h = hl.HazardShadow(1280, 720)
    h.set_speech(True, True, 100.0)
    ev = []
    for i in range(steps):
        now = 100.0 + i * 0.2
        if hook:
            hook(h, i, now, ev)
        out = h.update(now, (0, 0), (0, 0), [], None,
                       dict(seq=i, t_cap=now - .01, shift=(0, 0), props=props_fn(i), info={}), "ok")
        for d in out:
            ev.append(dict(i=i, t=round(now, 2), kind=d["kind"], pid=d["ptrack"], aid=d.get("attempt"), box=d["box"]))
    return h, ev


def rep(h, e, status):
    """Report as the main loop does: with the attempt number when the build provides one."""
    if e["aid"] is None:
        h.ack(e["pid"], status)
    else:
        h.ack(e["pid"], status, e["aid"])


def kinds(ev):
    return [(e["t"], e["kind"], e["pid"], e["aid"]) for e in ev]


def warned_of(h, pid):
    for t in list(h.tracks) + [dd[0] for dd in h.dead]:
        if t.id == pid:
            return t.warned
    return "track gone"


# ================================================================== A: one attempt per speech request
def approach(i):
    """One object: still at relative depth 4, then nearer (2.6) -> a first warning, then an urgent one for the SAME track."""
    z = 4. if i < 15 else max(2.6, 4. - .1 * (i - 14))
    return [dict(box=BOX, z=z, in_path=True)]


def two_reports(first_status, urgent_status, urgent_first=False, steps=85):
    """The first warning is still unsettled when the urgent one is decided. Then both final reports arrive, one step
    apart, in the given order."""
    def hook(h, i, now, ev):
        first = ev[0] if ev else None
        urg = next((e for e in ev if e["kind"] == "urgent"), None)
        if first and i == first["i"] + 1:
            rep(h, first, "started")
        if urg is None:
            return
        a, b = ((urg, urgent_status), (first, first_status)) if urgent_first else ((first, first_status), (urg, urgent_status))
        if i == urg["i"] + 1 and a[1]:
            rep(h, a[0], a[1])
        if i == urg["i"] + 2 and b[1]:
            rep(h, b[0], b[1])
    return run(steps, approach, hook)


def a_cases():
    h, ev = two_reports("cut:4.08:1.30", "failed:launch")
    urg = [e for e in ev if e["kind"] == "urgent"]
    check("A1 first warning reports 'cut' (delivered) AFTER the urgent decision, then the urgent one fails to launch "
          "-> the urgent warning is decided again", len(urg) >= 2, kinds(ev))
    check("A1b ... and the repeat is a new attempt with its own number", len(urg) >= 2 and urg[0]["aid"] is not None
          and len({e["aid"] for e in ev}) == len(ev), kinds(ev))

    h, ev = two_reports("completed", "failed:launch", urgent_first=True)
    check("A2 same, reports in the other order (urgent failure first, late 'completed' of the first) -> urgent decided "
          "again", sum(e["kind"] == "urgent" for e in ev) >= 2, kinds(ev))

    h, ev = two_reports("failed:exit1:0.2", "completed")
    check("A3 the FIRST warning fails, the urgent one completes -> no repeat, the hazard stays warned by the urgent "
          "warning, 1 delivered and 1 not delivered",
          len(ev) == 2 and str(warned_of(h, ev[0]["pid"])[2]) == "urgent" and h.n.get("delivered") == 1
          and h.n.get("undelivered") == 1, (kinds(ev), warned_of(h, ev[0]["pid"]), h.n))

    for name, uf in (("A4 both fail (first, then urgent)", False), ("A5 both fail (urgent, then first)", True)):
        h, ev = two_reports("failed:exit1:0.2", "failed:launch", urgent_first=uf)
        nxt = ev[2] if len(ev) > 2 else None
        check(name + " -> nothing was delivered, so the hazard is NOT warned: the next decision is a first warning "
              "again ('new'), not a state restored from the undelivered first one",
              nxt is not None and nxt["kind"] == "new" and nxt["pid"] == ev[0]["pid"], kinds(ev))

    def stale(h, i, now, ev):
        first = ev[0] if ev else None
        urg = next((e for e in ev if e["kind"] == "urgent"), None)
        if first and i == first["i"] + 1:
            rep(h, first, "completed")                       # settled long before the urgent decision
        if urg and i == urg["i"] + 1:
            rep(h, first, "failed:launch")                   # a second, stale report of that settled attempt
        if urg and i == urg["i"] + 2:
            stale.still = getattr(h, "attempts", {}).get(urg["aid"]) is not None
            rep(h, urg, "completed")
    stale.still = None
    h, ev = run(85, approach, stale)
    check("A6 a stale report naming an already settled attempt is ignored: the urgent attempt is still unsettled after "
          "it, then completes; one urgent decision, 2 delivered, 0 not delivered",
          stale.still is True and sum(e["kind"] == "urgent" for e in ev) == 1 and h.n.get("delivered") == 2
          and not h.n.get("undelivered"), (stale.still, kinds(ev), h.n))

    def silent_first(h, i, now, ev):
        urg = next((e for e in ev if e["kind"] == "urgent"), None)
        if urg and i == urg["i"] + 1:
            rep(h, urg, "completed")
    h, ev = run(110, approach, silent_first)                 # 22 s: past the 15 s report limit of the first attempt
    check("A7 timeout per attempt: the first warning never reports, the urgent one completes -> the first is closed as "
          "not delivered at its limit, the delivered urgent warning stands (one urgent decision), nothing left open",
          sum(e["kind"] == "urgent" for e in ev) == 1 and h.n.get("undelivered") == 1 and h.n.get("delivered") == 1
          and not getattr(h, "attempts", {"x": 1}) and not h.pending
          and str(warned_of(h, ev[0]["pid"])[2]) == "urgent", (kinds(ev), h.n, warned_of(h, ev[0]["pid"])))

    def prompt(h, i, now, ev):
        if ev and i == ev[0]["i"] + 1:
            rep(h, ev[0], "completed")
    h0, ev0 = run(40, approach, prompt)                      # control: first warning settled at once
    h1, ev1 = run(40, approach, None)                        # first warning still unsettled
    u0 = next((e["i"] for e in ev0 if e["kind"] == "urgent"), None)
    u1 = next((e["i"] for e in ev1 if e["kind"] == "urgent"), None)
    check("A8 urgent interruption is preserved: the urgent decision comes on the same depth map whether the first "
          "warning is settled or still unsettled", u0 is not None and u0 == u1, (kinds(ev0), kinds(ev1)))

    def single(status):
        def hook(h, i, now, ev):
            if ev and i == ev[0]["i"] + 1:
                rep(h, ev[0], status)
        return run(30, lambda i: [dict(box=BOX, z=4., in_path=True)], hook)
    h, ev = single("completed")
    check("A9 control: one warning, completed -> no repeat", len(ev) == 1, kinds(ev))
    h, ev = single("failed:launch")
    check("A10 control: one warning, failed -> decided again", len(ev) >= 2, kinds(ev))
    def no_number(h, i, now, ev):
        if ev and i == ev[0]["i"] + 1:
            h.ack(ev[0]["pid"], "completed")
    h, ev = run(30, lambda i: [dict(box=BOX, z=4., in_path=True)], no_number)
    check("A11 a report WITHOUT an attempt number (older caller) still settles the warning", len(ev) == 1
          and h.n.get("delivered") == 1, (kinds(ev), h.n))

    # older callers (and the reviewer's own checks) report WITHOUT an attempt number while two attempts are open
    def legacy(first_final):
        def hook(h, i, now, ev):
            first = ev[0] if ev else None
            urg = next((e for e in ev if e["kind"] == "urgent"), None)
            if first and i == first["i"] + 1:
                h.ack(first["pid"], "started")
            if urg and i == urg["i"] + 1 and first_final:
                h.ack(first["pid"], first_final)
            if urg and i == urg["i"] + 2:
                h.ack(urg["pid"], "failed:launch")
        return run(85, approach, hook)
    h, ev = legacy(None)
    check("A15 no attempt numbers, the first warning has started and never ends, then 'failed:launch' arrives -> it is "
          "the urgent warning that failed (a started playback cannot fail to launch): urgent decided again",
          sum(e["kind"] == "urgent" for e in ev) >= 2, kinds(ev))
    h, ev = legacy("completed")
    check("A16 no attempt numbers, late 'completed' of the first warning, then 'failed:launch' -> urgent decided again",
          sum(e["kind"] == "urgent" for e in ev) >= 2 and h.n.get("delivered") == 1, (kinds(ev), h.n))


def a_source():
    s = open(B.ROOT + "/detect_demo.py").read()
    i = s.find("hz.ack(")
    line = s[s.rfind("on_result", 0, i):s.find("\n", i)] if i >= 0 else ""
    check("A12 the main loop's speech callback passes the decision's attempt number to hz.ack",
          'hd.get("attempt")' in line and "hz.ack(pid, st, aid)" in line, line[:200])


def a_speaker(urgent_ok):
    """The real Speaker class wired as in the main loop. Silent stand-in players only."""
    d = B.load("demo", "detect_demo.py") if "demo" not in sys.modules else sys.modules["demo"]
    bad = ["/missing/safestep_standin_player"]
    sp = d.Speaker("v", 0, 0, 5.0, cmd_for=lambda text: (
        bad if (text == "Urgent hazard" and not urgent_ok and not a_speaker.heal)
        else [sys.executable, "-c", "import time;time.sleep(%s)" % ("0.6" if text == "Urgent hazard" else "20")]))
    a_speaker.heal = False
    h = hl.HazardShadow(1280, 720)
    start = time.monotonic()
    h.set_speech(True, True, start)
    ev, acks, seq = [], [], 0

    def report(pid, aid, status):
        acks.append((round(time.monotonic() - start, 2), pid, aid, status))
        if aid is None:
            h.ack(pid, status)
        else:
            h.ack(pid, status, aid)
    try:
        while time.monotonic() - start < 8:
            now = time.monotonic()
            el = now - start
            z = 4. if el < 1 else max(2.6, 4. - (el - 1) * .7)
            latest = dict(seq=seq, t_cap=now - .01, shift=(0, 0), props=[dict(box=BOX, z=z, in_path=True)], info={})
            seq += 1
            for dd in h.update(now, (0, 0), (0, 0), [], None, latest, "ok"):
                ev.append((round(el, 2), dd["kind"], dd["ptrack"], dd.get("attempt")))
                if dd["kind"] == "urgent" and len([e for e in ev if e[1] == "urgent"]) >= 2:
                    a_speaker.heal = True                    # the retry finds a working player
                sp.say("Urgent hazard" if dd["kind"] == "urgent" else "First hazard",
                       priority=3 if dd["kind"] == "urgent" else 2, protect_s=1.3,
                       on_result=lambda st, pid=dd["ptrack"], aid=dd.get("attempt"): report(pid, aid, st))
            time.sleep(.05)
    finally:
        sp.close()
        sp.thread.join(timeout=3)
    return h, ev, acks, not sp.thread.is_alive()


a_speaker.heal = False


def a_speaker_cases():
    h, ev, acks, stopped = a_speaker(urgent_ok=False)
    urg = [e for e in ev if e[1] == "urgent"]
    check("A13 real Speaker: the urgent warning interrupts the first (reported 'cut' = delivered), its own player "
          "cannot be started -> the urgent warning is decided again and that repeat completes; worker stopped",
          len(urg) >= 2 and any(a[3] == "failed:launch" for a in acks)
          and any(a[3] == "completed" and a[2] == urg[-1][3] for a in acks) and stopped, (ev, acks))
    h, ev, acks, stopped = a_speaker(urgent_ok=True)
    check("A14 real Speaker, both players work -> one first warning, one urgent warning, no repeat, 2 delivered",
          [e[1] for e in ev] == ["new", "urgent"] and h.n.get("delivered") == 2 and not h.n.get("undelivered")
          and stopped, (ev, acks, h.n))


# ================================================================== G: region coverage and its delivery
def frag(extra=None):
    """Region A (large) is warned and then replaced by a small piece B inside it at the same depth."""
    def props(i):
        if i <= 7:
            return [dict(box=BIG, z=4., in_path=True)]
        return extra(i) if extra else [dict(box=SMALL, z=4., in_path=True)]
    return props


def at(index, status):
    def hook(h, i, now, ev):
        if ev and i == index:
            rep(h, ev[0], status)
    return hook


def has(ev, box, after=-1):
    return any(e["box"] == box and e["i"] > after for e in ev)


def g_cases():
    h, ev = run(65, frag(), at(15, "failed:exit1:0.2"))
    check("G1 the region's warning fails AFTER piece B inherited its coverage -> B gets its own warning",
          has(ev, SMALL), (kinds(ev), [(t.id, t.warned) for t in h.tracks]))
    h, ev = run(65, frag(), at(15, "completed"))
    check("G2 control: the region's warning completes -> B stays covered, no duplicate", not has(ev, SMALL)
          and len(ev) == 1, kinds(ev))
    h, ev = run(65, frag(), at(6, "failed:exit1:0.2"))
    check("G3 control: the region's warning fails BEFORE B appears -> B gets its first warning", has(ev, SMALL), kinds(ev))

    def gone(i):                                             # B is seen, disappears (revival cache), comes back
        return [dict(box=SMALL, z=4., in_path=True)] if (i <= 14 or i >= 27) else []
    h, ev = run(70, frag(gone), at(22, "failed:exit1:0.2"))
    check("G4 B is in the revival cache when the region's warning fails; B comes back as the same identity -> warned",
          has(ev, SMALL, after=22) and h.ids["revived"] >= 1, (kinds(ev), h.ids, [(t.id, t.warned) for t in h.tracks]))
    h, ev = run(70, frag(gone), at(22, "completed"))
    check("G5 control: same, but the region's warning completes -> B revived, still covered, no duplicate",
          not has(ev, SMALL) and h.ids["revived"] >= 1, (kinds(ev), h.ids))

    def two(i):
        return [dict(box=SMALL, z=4., in_path=True), dict(box=SMALL2, z=4., in_path=True)]
    h, ev = run(80, frag(two), at(15, "failed:exit1:0.2"))
    check("G6 two pieces inherited the coverage -> after the failure neither is left silently covered",
          not [t.id for t in h.tracks if t.warned is not None and str(t.warned[2]).startswith("covered by a region")
               and getattr(t, "cover_src", "absent") is not None] and has(ev, SMALL) | has(ev, SMALL2),
          (kinds(ev), [(t.id, t.warned, getattr(t, "cover_src", "absent")) for t in h.tracks]))

    def comes_and_goes(i):                                   # B covered, comes nearer (urgent), goes back to depth 4
        z = 4. if i < 30 else (max(2.6, 4. - .1 * (i - 30)) if i < 46 else min(4., 2.6 + .1 * (i - 45)))
        return [dict(box=SMALL, z=z, in_path=True)]

    def restore(source_status):
        def hook(h, i, now, ev):
            if ev and i == ev[0]["i"] + 1:
                rep(h, ev[0], "started")
            urg = next((e for e in ev if e["kind"] == "urgent"), None)
            if urg and i == 62:
                rep(h, ev[0], source_status)                 # the REGION's warning: its final report, late
            if urg and i == 63:
                rep(h, urg, "failed:launch")                 # B's own urgent warning was not delivered either
        return run(95, frag(comes_and_goes), hook)
    h, ev = restore("failed:exit1:0.2")
    urg = next((e for e in ev if e["kind"] == "urgent"), None)
    check("G7 'restore to' copy: B (covered) gets an urgent warning that later fails; the region's warning failed too "
          "-> B is NOT restored to 'covered': it is warned again",
          urg is not None and urg["box"] == SMALL and has(ev, SMALL, after=62), (kinds(ev), [(t.id, t.warned) for t in h.tracks]))
    h, ev = restore("completed")
    urg = next((e for e in ev if e["kind"] == "urgent"), None)
    check("G8 control: the region's warning completed -> B's failed urgent warning restores the (delivered) coverage, "
          "no further warning while B is back at the warned depth",
          urg is not None and not has(ev, SMALL, after=62), kinds(ev))


for name, fn in (("A attempt cases", a_cases), ("A12 source", a_source), ("A13/A14 Speaker cases", a_speaker_cases),
                 ("G coverage cases", g_cases)):
    attempt(name + " could not run on this build", fn)
B.finish(fails)
