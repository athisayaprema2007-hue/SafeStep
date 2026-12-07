#!/usr/bin/env python3
"""Regression case for a defect of v9.16 fix I(c) found in the stationary live run of 23/24 November 2026 (32 hazard
layer errors in 20 minutes). A revived identity had its foot history EMPTIED; when another piece on the same depth map
was then compared with it, foot_med() indexed an empty list (IndexError) and the hazard layer's whole update for that
map was abandoned (counted in n["errors"], no decision for any object on that map).
No camera, GPU inference, microphone or sound: synthetic proposals and the real hazard layer.
Run against any build:  SAFESTEP_BUILD=<build folder> python3 test_v916b.py
R1 fails on v9.16 as delivered. R2-R4 are controls."""
import _buildroot as B

B.use()
import hazard_layer as hl  # noqa: E402

fails = 0
W, H = 1280, 720


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{str(info)[:480]}]"), flush=True)
    fails += 0 if cond else 1


def piece(x, y=160, z=4.0, w=80, hh=160):
    return dict(box=[x, y, x + w, y + hh], z=z, in_path=True)


def run(h, maps, dt=0.25):
    out = []
    h.set_speech(True, True, 100.0)
    for i, props in enumerate(maps):
        t = 100 + dt * i
        for dd in h.update(t, (0, 0), (0, 0), [], None, dict(seq=i, t_cap=t - .01, shift=(0, 0), props=props, info={}),
                           "ok"):
            out.append((i, dd["kind"], dd["ptrack"]))
            if dd.get("delivery") == "pending":
                h.ack(dd["ptrack"], "completed", dd["attempt"])
    return out


def scenario(gap, seen):
    """As in the live log (map 297 of the run): A stays in view. C is seen for `seen` map(s) and is then missing for
    `gap` maps. It comes back on a map that ALSO holds a piece never seen before (B, listed after C)."""
    a = piece(350)
    c = piece(700, y=380, z=3.0, w=200, hh=150)
    b = piece(1000, y=0, z=5.7, w=60, hh=320)
    return ([[a] for _ in range(10)] + [[a, c] for _ in range(seen)] + [[a] for _ in range(gap)]
            + [[a, c, b] for _ in range(10)])


worst = None
for gap, seen in [(g, s) for g in (3, 6, 10, 16, 24) for s in (1, 2, 6)]:
    h = hl.HazardShadow(W, H)
    out = run(h, scenario(gap, seen))
    row = ((gap, seen), h.n["errors"], h.ids["revived"], h.ids["born"], [o for o in out if o[1] == "new"])
    if h.ids["revived"] and (worst is None or row[1] > worst[1]):
        worst = row
check("R0 the scenario does revive an identity (otherwise this file tests nothing)", worst is not None, worst)
if worst is not None:
    key, errs, rev, born, news = worst
    check("R1 an identity revived on a map that also holds a piece never seen before: NO hazard-layer error (v9.16 as "
          "delivered: IndexError, that map's update abandoned and every later one while the identity lives)",
          errs == 0, worst)
    check("R2 control: three objects, three identities; none is warned twice",
          born == 3 and len(news) == len({n[2] for n in news}) <= 3, worst)
h = hl.HazardShadow(W, H)
out = run(h, [[piece(350)] for _ in range(10)] + [[] for _ in range(10)] + [[piece(350)] for _ in range(10)])
check("R3 control: revival alone (no other piece) raises no error and gives no second warning",
      h.n["errors"] == 0 and len([o for o in out if o[1] == "new"]) == 1, (dict(h.n), out))
h = hl.HazardShadow(W, H)
out = run(h, [[piece(350), piece(900, y=300, z=2.5, w=120, hh=220)] for _ in range(20)])
check("R4 control: two steady separate objects: two identities, two first warnings, no error",
      h.n["errors"] == 0 and h.ids["born"] == 2 and len([o for o in out if o[1] == "new"]) == 2, (dict(h.n), out))
B.finish(fails)
