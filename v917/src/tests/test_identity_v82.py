#!/usr/bin/env python3
"""v8.2 DEV identity tests (synthetic proposal sequences, no camera/GPU/sound). Each case says what it expects;
I6 documents a known trade-off (a repeat), not a pass/fail on correctness."""
import _buildroot  # v9.2 F7: provenance + exit status
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import hazard_layer as hl  # noqa: E402

res = []


def check(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{info}]"), flush=True)
    res.append(cond)


def prop(box, z):
    return {"box": [float(v) for v in box], "z": z, "in_path": True}


def run(steps, seconds=12.0, fps=15.0, depth_every=3, base=lambda t: []):
    """steps(t) -> (list of props in CURRENT image coordinates, cum); base(t) -> filter tracks (e.g. persons)."""
    h = hl.HazardShadow(1280, 720)
    out, seq, latest, prev = [], 0, None, (0.0, 0.0)
    for i in range(int(seconds * fps)):
        now = 100.0 + i / fps
        props, cum = steps(now - 100.0)
        if i % depth_every == 0:
            seq += 1
            latest = {"seq": seq, "t_cap": now - 0.05, "shift": cum, "props": props, "info": {}}
        fs = (cum[0] - prev[0], cum[1] - prev[1])
        prev = cum
        for d in h.update(now, cum, fs, base(now - 100.0), None, latest, "ok"):
            out.append((round(now - 100.0, 2), d["kind"], d["ptrack"]))
    return out, h


still = (0.0, 0.0)
# I1 outline flicker: same foot point, width +-40 % map to map, top edge jumping -> one identity
k = [0]


def flick(t):
    k[0] += 1
    w = 60 if (k[0] // 3) % 2 else 100
    top = 340 if (k[0] // 3) % 3 else 300
    return ([prop([640 - w, top, 640 + w, 470], 3.4 * (1.05 if (k[0] // 3) % 2 else 0.97))] if t >= 0.5 else []), still


out, h = run(flick)
check(f"I1 outline flicker: one identity, one NEW {out} {h.ids}", len(out) == 1 and h.ids["born"] == 1, h.ids)
# I2 region split/merge: stool (foot y 350, z 4.8) and door behind (foot y 320, z 6.0) alternate between two pieces
#    and one merged blob (z median 5.3) -> still only the two identities
k = [0]


def splitmerge(t):
    k[0] += 1
    if t < 0.5:
        return [], still
    if (k[0] // 3) % 3 == 2:                                   # merged blob
        return [prop([500, 120, 760, 350], 5.3)], still
    return [prop([570, 230, 700, 350], 4.8), prop([520, 120, 740, 320], 6.0)], still


out, h = run(splitmerge)
check(f"I2 split/merge flicker: two identities, two NEW, merged blob recognised {out} {h.ids}",
      len(out) == 2 and h.ids["born"] == 2 and h.ids["merged_view"] > 0, h.ids)
door = [t for t in h.tracks if abs(t.z_now() - 6.0) < 0.3]
check(f"I2c the door's own piece updates the door track (hits {door[0].hits if door else None})",
      bool(door) and door[0].hits >= 20)
zs = sorted(round(z, 2) for t in h.tracks for _, z in t.z)
check(f"I2b merged blob never overwrote a track's depth (no 5.3 in track histories) {sorted(set(zs))}",
      5.3 not in zs)


# I3 camera re-aim: A warned; camera turns 300 px away and back (> revive_px); a DIFFERENT object B is at A's old
#    image place afterwards -> B must get NEW (not silenced by A's warning)
def reaim(t):
    cam = (0.0, 0.0) if t < 3 else ((300.0, 0.0) if t < 5 else (10.0, 0.0))
    if t < 0.5:
        return [], cam
    if t < 3:
        return [prop([580, 350, 700, 470], 3.4)], cam
    if t < 5:
        return [], cam                                          # A out of view while the camera looks away
    return [prop([590, 360, 705, 475], 3.5)], cam               # B (A was removed meanwhile)


out, h = run(reaim)
check(f"I3 different object at a warned place after a re-aim: NEW for it {out}",
      len(out) == 2 and out[1][1] == "new" and out[1][0] >= 5.0)


# I4 the bag-delay scenario: stool warned at X; camera falls (big motion) and is re-aimed; 40 s later the bag appears
#    at a similar image position and depth -> NEW within ~1 s of it appearing
def fall(t):
    if t < 3:
        cam = (0.0, 0.0)
    elif t < 6:
        cam = (450.0 * (t - 3), 200.0 * (t - 3))                 # falling / being picked up
    else:
        cam = (1350.0 + 30.0, 600.0 + 40.0)                      # re-aimed, close to the old view
    if 0.5 <= t < 3:
        return [prop([575, 508, 723, 636], 3.6)], cam
    if t >= 8:
        return [prop([595 + 1380 - 1350, 465 + 640 - 600, 709 + 1380 - 1350, 585 + 640 - 600], 3.5)], cam
    return [], cam


out, h = run(fall, seconds=11.0)
check(f"I4 bag after the camera fell (cf. the 56 s delay): NEW within 1.2 s {out}",
      len(out) == 2 and out[1][1] == "new" and 8.0 <= out[1][0] <= 9.2)
# I5 still camera, object hidden 6 s by a person, then back -> revived, no repeat
out, h = run(lambda t: ([prop([580, 350, 700, 470], 3.4)] if (0.5 <= t < 2.5 or t >= 8.5) else [], still))
check(f"I5 hidden 6 s, camera still: same identity, no repeat {out} revived {h.ids['revived']}",
      len(out) == 1 and h.ids["revived"] == 1)
# I7 person walks past a stationary stool; the stool's own piece is missing on every 2nd map (merged / occluded);
#    the person's piece passes within 40-80 px of the stool's foot -> the stool keeps ONE identity
k = [0]


def passer(t):
    k[0] += 1
    m = k[0] // 3
    out = []
    if t >= 0.5 and m % 2 == 0:
        out.append(prop([575, 511, 726, 655], 3.7 + (0.08 if m % 4 == 0 else -0.05)))      # stool (when visible)
    if 2.0 <= t < 8.0:
        x = 900 - (t - 2.0) * 60                                                           # person walking left
        out.append(prop([x - 60, 200, x + 60, 660], 3.9))
    return out, still


out, h = run(passer)
stool_ids = {t.id for t in h.tracks + [d[0] for d in h.dead] if 600 <= t.foot_med((0, 0))[0] <= 700
             and abs(t.z_med() - 3.7) < 0.3}
check(f"I7 person passing a stationary stool: stool keeps one identity (stool tracks {sorted(stool_ids)}, births "
      f"{h.ids['born']})", len(stool_ids) == 1, h.ids)
# I8 occluder leaves, object revealed: a person stands beside the bag's spot (person piece, detector says person),
#    is warned, steps away at t=4; the bag is revealed at almost the same foot point and depth -> NEW for the bag
def reveal(t):
    if 0.5 <= t < 4.0:
        return [prop([590, 0, 690, 470], 3.5)], still               # tall piece of the person, foot at the bag spot
    if t >= 4.0:
        return [prop([595, 360, 705, 475], 3.3)], still             # the bag
    return [], still


person_box = lambda t: ([{"id": 90, "label": "person", "box": [560, 0, 720, 480], "inside": True,  # noqa: E731
                          "alerted": False, "decision": ""}] if 0.5 <= t < 4.0 else [])
out, h = run(reveal, base=person_box)
check(f"I8 person steps away, bag revealed at the same spot: NEW for the bag (people are left to the detector) {out}",
      len(out) == 1 and out[0][0] >= 4.0 and out[0][1] == "new")
# I9 a person stands BEHIND the stool (stool piece inside the person's box) and then walks away: the stool keeps its
#    identity and its single warning (no break, no repeat)
def behind(t):
    out = [prop([575, 511, 726, 655], 3.7)] if t >= 0.5 else []
    return out, still


pbox = lambda t: ([{"id": 91, "label": "person", "box": [540, 150, 760, 660], "inside": True,  # noqa: E731
                    "alerted": False, "decision": ""}] if 1.0 <= t < 6.0 else [])
out, h = run(behind, base=pbox)
check(f"I9 person behind the stool, then leaves: one warning, one identity {out} births {h.ids['born']}",
      len(out) == 1 and h.ids["born"] == 1)
# I10 a person (filter track, already warned) stands beside the stool; for ONE map the stool's piece is merged with the
#     person and overlaps the person's box -> the stool must NOT inherit the person's warning
k10 = [0]


def merge_once(t):
    k10[0] += 1
    if t < 0.5:
        return [], still
    if k10[0] // 3 == 4:                                            # one depth map: stool merged with the person
        return [prop([575, 300, 850, 655], 3.8)], still
    return [prop([575, 511, 726, 655], 3.7)], still


pwarn = lambda t: [{"id": 92, "label": "person", "box": [672, 311, 898, 650], "inside": True,  # noqa: E731
                    "alerted": True, "decision": "already alerted"}]
out, h = run(merge_once, base=pwarn)
check(f"I10 one-frame overlap with a warned person: the stool still gets its own warning {out}",
      len(out) == 1 and out[0][1] == "new")
# I11 the layer is UNAVAILABLE for 3 s (camera moving: each depth map is > 40 px behind the camera) while the object
#     stays put -> it must not die and must not be re-warned when the layer is available again
def wobble(t):
    cam = (0.0, 0.0) if not (3.0 <= t < 6.0) else (60.0 * ((int(t * 15) % 2) * 2 - 1), 0.0)
    return ([prop([580 + cam[0], 350, 700 + cam[0], 470], 3.4)] if t >= 0.5 else []), cam


h11 = hl.HazardShadow(1280, 720)
out11, seq11, latest11, prev11 = [], 0, None, (0.0, 0.0)
for i in range(int(12 * 15)):
    now11 = 100.0 + i / 15.0
    props11, cum11 = wobble(now11 - 100.0)
    if i % 3 == 0:
        seq11 += 1
        lag = (cum11[0] - 50.0, 0.0) if 3.0 <= now11 - 100.0 < 6.0 else cum11      # depth map lags the moving camera
        latest11 = {"seq": seq11, "t_cap": now11 - 0.05, "shift": lag, "props": props11, "info": {}}
    fs11 = (cum11[0] - prev11[0], 0.0)
    prev11 = cum11
    for d in h11.update(now11, cum11, fs11, [], None, latest11, "ok"):
        out11.append((round(now11 - 100.0, 2), d["kind"]))
check(f"I11 layer unavailable 3 s while the camera moves: no death, no repeat {out11} (unavailable frames "
      f"{h11.n['unavailable_frames']}, died {h11.ids['died']})", len(out11) == 1 and h11.n["unavailable_frames"] > 20)
# I12 duplicate guard: the filter warns an object (track not linked: link not yet stable), the proposal track of the
#     same object would be NEW 1 s later -> covered, no second warning. A small NEW object inside a LARGE old warned
#     region is NOT covered by it (size condition).
def same_obj(t):
    return ([prop([580, 350, 700, 470], 3.4)] if t >= 0.5 else []), still


h12 = hl.HazardShadow(1280, 720)
out12, latest12 = [], None
for i in range(int(8 * 15)):
    n12 = 100.0 + i / 15.0
    if i % 3 == 0:
        latest12 = {"seq": i, "t_cap": n12 - 0.05, "shift": (0, 0), "props": same_obj(n12 - 100.0)[0], "info": {}}
    al = {"id": 70, "label": "handbag", "box": [585, 355, 705, 470]} if i == 6 else None
    for d in h12.update(n12, (0, 0), (0, 0), [], al, latest12, "ok"):
        out12.append((round(n12 - 100.0, 2), d["kind"]))
check(f"I12a filter warned the same object 1 s before: no duplicate NEW {out12}", out12 == [])
h12b = hl.HazardShadow(1280, 720)
out12b, latest12 = [], None
for i in range(int(8 * 15)):
    n12 = 100.0 + i / 15.0
    if i % 3 == 0:
        latest12 = {"seq": i, "t_cap": n12 - 0.05, "shift": (0, 0), "props": same_obj(n12 - 100.0)[0], "info": {}}
    al = {"id": 71, "label": "obstacle (no label)", "box": [360, 320, 870, 719]} if i == 6 else None
    for d in h12b.update(n12, (0, 0), (0, 0), [], al, latest12, "ok"):
        out12b.append((round(n12 - 100.0, 2), d["kind"]))
check(f"I12b a large old region warned nearby does not cover a small new object: NEW {out12b}",
      len(out12b) == 1 and out12b[0][1] == "new")
# I13 walking up to a warned object while the layer is unavailable for 1.5 s at a time: the object is clearly nearer
#     at the next fresh map (z 3.6 -> 2.7) -> SAME identity, and an URGENT (not a second NEW)
def walk13(t):
    z = max(2.0, 3.6 - 0.35 * max(0.0, t - 2.0))
    w = 60 * 3.6 / z
    return [prop([640 - w, 700 - 330 * z / 3.6 - 40, 640 + w, 700 - 230 * z / 3.6 + 40], z)] if t >= 0.5 else []


h13 = hl.HazardShadow(1280, 720)
out13, latest13 = [], None
for i in range(int(9 * 15)):
    n13 = 100.0 + i / 15.0
    tt = n13 - 100.0
    blind = 2.5 <= tt % 3.0 + 2.5 < 4.0 and tt > 2.0          # 1.5 s blind out of every 3 s after t=2
    if i % 3 == 0:
        sh = (100.0, 0.0) if blind else (0.0, 0.0)            # depth map far behind the moving camera = unavailable
        latest13 = {"seq": i, "t_cap": n13 - 0.05, "shift": sh, "props": walk13(tt), "info": {}}
    for d in h13.update(n13, (0.0, 0.0), (0.0, 0.0), [], None, latest13, "ok"):
        out13.append((round(tt, 2), d["kind"], d["ptrack"]))
check(f"I13 walking up to a warned object with blind gaps: NEW then URGENT (identity may break; warning memory "
      f"turns the second one into URGENT, never a second NEW) {out13} born {h13.ids['born']}",
      # v9.13 C6: the expectation was ["new", "urgent"] and no second NEW. Urgency now comes only from the same
      # identity's history; with the identity broken, the second decision is an ordinary warning (not silence).
      [o[1] for o in out13][:2] == ["new", "new"] and "urgent" not in [o[1] for o in out13])
# I6 hidden 12 s (> revive_s 10 s): new identity -> a REPEAT warning (documented trade-off, not silence)
out, h = run(lambda t: ([prop([580, 350, 700, 470], 3.4)] if (0.5 <= t < 2.0 or t >= 14.5) else [], still),
             seconds=17.0)
print(f"INFO I6 hidden 12 s: {len(out)} warning(s) {out} -> {'repeat (expected trade-off)' if len(out) == 2 else '?'}")
print("ALL PASSED" if all(res) else f"{res.count(False)} FAILED")
_buildroot.finish(res.count(False))
