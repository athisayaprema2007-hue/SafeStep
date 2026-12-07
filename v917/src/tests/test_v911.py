#!/usr/bin/env python3
"""Cases for the causes traced on 2026-11-22 (TRACE_V911.md). No camera, GPU inference, microphone, player or sound.
L  the proposals LOGGED in the live rounds of 2026-11-15 (what the depth layer actually produced, map by map) are fed
   through the build's hazard layer with the real corridor. Skipped where those logs are not present.
P  in-path enter / stay rule, synthetic.      N  "nearer at this bearing" and unspoken decisions.
S  sensor and water-probe speech from the published sensor state.
Run against any build:  SAFESTEP_BUILD=<build folder> python3 test_v911.py     (v9.10 FAILS P1, N1 and all S cases)"""
import glob
import json
import os

import _buildroot as B

B.use()
import hazard_layer as hl  # noqa: E402

d = B.load("demo", "detect_demo.py")
fails = 0
W, H = 1280, 720
# copies of the proposals logs the live rounds wrote (text only), kept outside every build folder
LIVE = sorted(glob.glob(os.path.expanduser("~/safestep/checks/live_logs_20261115/proposals_20261115-*.jsonl")))


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{str(info)[:460]}]"), flush=True)
    fails += 0 if cond else 1


def attempt(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        check(name, False, f"{type(e).__name__}: {e}")


def layer():
    cor = d.Corridor("0.30,0.70,0.42,0.58,0.45", W, H)
    h = hl.HazardShadow(W, H, corridor=cor, min_overlap=0.25, min_height_frac=0.08)
    return h


def bearing(b):
    cx = 0.5 * (b[0] + b[2])
    return "left" if cx < 540 else ("right" if cx > 700 else "ahead")


def feed(h, maps, speak=True):
    """maps: [(t, [props])]. One update per depth map; every decision is reported 'completed' on the next map
    (the voice works), so what is counted is the layer's own behaviour. -> decisions [(t, kind, bearing, track)]."""
    out, due = [], []
    h.set_speech(True, speak, maps[0][0])
    for seq, (t, props) in enumerate(maps):
        h.set_speech(True, speak, t)
        for pid, aid in due:
            h.ack(pid, "completed", aid) if aid is not None else h.ack(pid, "completed")
        due = []
        for dd in h.update(t, (0, 0), (0, 0), [], None, dict(seq=seq, t_cap=t - .01, shift=(0, 0), props=props, info={}), "ok"):
            out.append((round(t - maps[0][0], 1), dd["kind"], bearing(dd["box"]), dd["ptrack"]))
            if dd.get("delivery") == "pending":
                due.append((dd["ptrack"], dd.get("attempt")))
    return out


def live_maps(path):
    rows = [json.loads(l) for l in open(path) if l.strip()]
    return [(r["t_cap"], [dict(box=p["box"], z=p["z"], in_path=True) for p in r["in_path"]]) for r in rows]


def l_cases():
    if not LIVE:
        print("SKIP L live-log replay: the proposals logs of the live rounds are not on this machine", flush=True)
        return
    tot_left, rounds_left, churn, rows = 0, 0, 0, []
    for p in LIVE:
        maps = live_maps(p)
        if len(maps) < 60:
            continue
        h = layer()
        dec = feed(h, maps)
        left = [x for x in dec if x[2] == "left"]
        n_left_maps = sum(1 for _, props in maps if any(bearing(q["box"]) == "left" for q in props))
        rows.append((os.path.basename(p)[10:-6], len(maps), n_left_maps, len(left), len(dec), h.ids["born"], h.ids["died"]))
        if n_left_maps >= 0.9 * len(maps):                   # the object on the left was proposed throughout
            rounds_left += 1
            tot_left += 1 if left else 0
        churn += h.ids["died"]
    for r in rows:
        print(f"INFO L {r[0]}: {r[1]} maps, left object proposed on {r[2]}, decisions for it {r[3]}, all decisions "
              f"{r[4]}, identities born {r[5]} / died {r[6]}", flush=True)
    # v9.13: this used to demand that the object on the left be decided in at least 4 rounds. It is side furniture
    # (picture of 2026-11-22). How consistently it is treated is measured in measure_v913.py, not asserted here.
    print(f"INFO L the side furniture on the left was decided in {tot_left} of {rounds_left} rounds", flush=True)
    still = [r for r in rows if r[0] in ("20261115-201312", "20261115-201551", "20261115-213900", "20261115-225713")]
    print(f"INFO L identities that died in the four still-scene rounds: {[(r[0], r[6]) for r in still]} "
          f"(total {sum(r[6] for r in still)}); the stability requirement is checked in requirements_open_v911.py", flush=True)
    rep = [r for r in rows if r[2] >= 0.9 * r[1] and r[0] != "20261115-203046"]
    print(f"INFO L decisions for the left object per still-scene round: {[(r[0], r[3]) for r in rep]}; the no-repeat "
          f"requirement is checked in requirements_open_v911.py", flush=True)
    check("L3 control: no still-scene round has more than 4 decisions (hysteresis must not multiply warnings)",
          bool(still) and all(r[4] <= 4 for r in still), [(r[0], r[4]) for r in still])


def series(widths, x0=383, y1=270, y2=720, z=2.5, t0=100.0, dt=0.25):
    return [(t0 + i * dt, [dict(box=[x0, y1, x0 + w, y2], z=z, in_path=True)]) for i, w in enumerate(widths)]


def p_cases():
    # the live left object: its outline is mostly 60-125 px wide (under the 128 px the enter rule needs at this row)
    # and now and then wider. Corridor at the bottom row: x 384..896.
    widths = [90, 100, 110, 150, 150, 150, 95, 80, 100, 61, 120, 100, 90, 105, 70, 110, 100, 95, 88, 100] * 3
    h = layer()
    dec = feed(h, series(widths))
    check("P1 an object at the edge of the route that satisfies the ENTER rule only now and then: once tracked it "
          "stays (one identity, one decision, it does not die)", len(dec) == 1 and h.ids["born"] == 1
          and h.ids["died"] == 0, (dec, h.ids))
    h = layer()
    dec = feed(h, series([70, 80, 90, 100, 110, 120, 100, 90, 80, 110] * 6))
    check("P2 control: a sliver that NEVER satisfies the enter rule (always under 25 % of the corridor width) is "
          "never tracked and never decided", not dec and h.ids["born"] == 0, (dec, h.ids))
    h = layer()
    maps = series([150] * 12) + [(103.0 + i * 0.25, [dict(box=[150, 270, 300, 720], z=2.5, in_path=True)]) for i in range(40)]
    dec = feed(h, maps)
    check("P3 control: an object that moves out of the corridor (base centre outside, under 15 %) is dropped: "
          "one decision while it was inside, nothing for the place outside",
          len(dec) == 1 and all(t.last_t < 103.5 for t in h.tracks), (dec, [(t.id, t.last_t) for t in h.tracks]))
    h = layer()
    maps = series([150] * 8) + [(102.0 + i * 0.25, [dict(box=[383, 270, 483, 720], z=2.5, in_path=True),
                                                    dict(box=[770, 400, 815, 520], z=3.4, in_path=True)]) for i in range(40)]
    dec = feed(h, maps)
    check("P4 control: staying does not let in an UNRELATED sliver elsewhere (another place and depth, under 25 %)",
          len(dec) == 1 and h.ids["born"] == 1, (dec, h.ids))


def n_cases():
    far = dict(box=[559, 190, 592, 332], z=5.10, in_path=True)      # live 21:39: the farther one, same bearing
    near = dict(box=[589, 332, 681, 417], z=3.58, in_path=True)

    def run(speak_far):
        h = hl.HazardShadow(W, H)
        ev, t = [], 100.0
        for i in range(60):
            t = 100.0 + i * 0.25
            voice = speak_far or i >= 24                    # muted during the first 6 s unless speak_far
            h.set_speech(True, voice, t)
            props = [far] if i < 20 else ([] if i < 24 else [near])      # far seen, gone (its track dies), near appears
            for dd in h.update(t, (0, 0), (0, 0), [], None, dict(seq=i, t_cap=t - .01, shift=(0, 0), props=props, info={}), "ok"):
                ev.append((round(t, 2), dd["kind"], dd.get("delivery"), dd["box"]))
                if dd.get("delivery") == "pending":
                    h.ack(dd["ptrack"], "completed", dd.get("attempt")) if dd.get("attempt") is not None else h.ack(dd["ptrack"], "completed")
        return ev
    ev = run(False)
    nearer = [e for e in ev if e[3] == near["box"]]
    check("N1 a farther obstruction was decided only while MUTED (never spoken); a nearer one at the same bearing "
          "then gets an ordinary first warning, not 'Warning,' (urgent)", bool(nearer) and nearer[0][1] == "new", ev)
    ev = run(True)
    nearer = [e for e in ev if e[3] == near["box"]]
    # v9.13: the expectation was "urgent". Owner 2026-11-22: urgency only from the same object's own history, never
    # from another object's earlier distance. Same scenario; the nearer one now gets an ordinary first warning.
    check("N2 (policy changed in v9.13) the farther one WAS spoken and delivered; the nearer one at the same bearing "
          "gets a first warning ('new'), not urgent", bool(nearer) and nearer[0][1] == "new", ev)


def state(now, mm=(-1, -1, -1, -1), water=0, alert="NONE", age=0.1, connected=True):
    labels = ("right", "left", "front", "back")
    return {"connected": connected, "last_line_mono": now - age, "water": water, "alert": alert,
            "sensors": {str(i + 1): {"label": labels[i], "mm": mm[i], "health": "OK" if mm[i] > 0 else "INV",
                                     "mono": now - age} for i in range(4)}}


def said(st, now, memory=None):
    m = d.SensorMonitor()
    m.evaluate(st, now)
    fn = getattr(d, "sensor_speech", None)
    if fn is None:
        return None, m
    return [x[0] for x in fn(m, now, {} if memory is None else memory)], m


def s_cases():
    now = 500.0
    out, m = said(state(now, water=1, alert="WATER"), now)
    check("S1 the water probe is wet (feed: water 1, alert WATER) -> 'Water detected. Please pause.' is to be spoken",
          out == ["Water detected. Please pause."], out)
    out, m = said(state(now, mm=(-1, -1, 180, -1)), now)
    check("S2 the front sensor reads 180 mm -> 'Very close, front sensor.'", out == ["Very close, front sensor."], out)
    out, m = said(state(now, mm=(250, -1, 120, -1), water=1, alert="WATER"), now)
    check("S3 water and two near readings together -> water first, then each sensor",
          out == ["Water detected. Please pause.", "Very close, right sensor.", "Very close, front sensor."], out)
    out, m = said(state(now), now)
    check("S4 control: all four sensors unknown (-1), probe dry -> nothing is said (unknown is not 'clear', and it is "
          "not an alarm)", out == [], out)
    out, m = said(state(now, mm=(-1, -1, 120, -1), water=1, alert="WATER", age=5.0), now)
    check("S5 control: the same readings but 5 s old (link lost) -> nothing is said from stale data; the link problem "
          "is reported as a degraded part", out == [] and any("sensors:" in k for k in m.problems()), (out, m.problems()))
    mem = {}
    a, m = said(state(now, water=1, alert="WATER"), now, mem)
    # v9.16 D (set-up only, expectation unchanged): the real Speaker reports every request; here the first warning is
    # reported delivered, as it would be. Without any report v9.16 treats it as still waiting and does not queue a copy.
    if "att:water" in mem:
        mem.setdefault("res:water", []).extend([[mem["att:water"], "started"], [mem["att:water"], "completed"]])
    b, m = said(state(now + 4, water=1, alert="WATER"), now + 4, mem)
    c, m = said(state(now + 11, water=1, alert="WATER"), now + 11, mem)
    check("S6 while the probe stays wet the warning is repeated at most every 10 s",
          a == ["Water detected. Please pause."] and b == [] and c == ["Water detected. Please pause."], (a, b, c))
    sup = open(os.path.join(B.ROOT, "supervisor.py")).read()
    vc = open(os.path.join(B.ROOT, "voice_cache.py")).read()
    check("S7 the supervisor starts the demo with sensor speech on, and the water phrase is among the phrases rendered "
          "in Buddy's voice", '"--sensor-voice"' in sup and "Water detected. Please pause." in vc)


for name, fn in (("L live-log replay", l_cases), ("P in-path cases", p_cases), ("N nearer-at-bearing cases", n_cases),
                 ("S sensor cases", s_cases)):
    attempt(name + " could not run on this build", fn)
B.finish(fails)
