"""Offline check of the corridor/tracking/alert logic with synthetic boxes (no camera, no speech)."""
import os  # noqa: F811
import _buildroot  # v9.2 F7: the build under test
import sys
sys.path.insert(0, _buildroot.ROOT)
import detect_demo as d

W, H = 1280, 720
P, CLOCK, COUCH = d.COCO.index("person"), d.COCO.index("clock"), d.COCO.index("couch")
cor = d.Corridor("0.30,0.70,0.42,0.58,0.45", W, H)    # current default corridor
results = []


def check(name, cond):
    results.append((name, cond))
    print(("PASS " if cond else "FAIL ") + name)


# Geometry only
print("clock:", cor.assess((560, 60, 720, 220), 0.25, 0.08))
check("wall clock (base high on wall) is outside", not cor.assess((560, 60, 720, 220), 0.25, 0.08)[0])
print("person at edge:", cor.assess((0, 150, 230, 719), 0.25, 0.08))
check("person beside corridor at image edge is outside", not cor.assess((0, 150, 230, 719), 0.25, 0.08)[0])
print("person centre:", cor.assess((520, 120, 800, 719), 0.25, 0.08))
check("person standing in corridor is inside", cor.assess((520, 120, 800, 719), 0.25, 0.08)[0])
print("couch centre:", cor.assess((380, 380, 980, 690), 0.25, 0.08))
check("couch across corridor is inside", cor.assess((380, 380, 980, 690), 0.25, 0.08)[0])

# Persistence + single alert + memory
f = d.ObstacleFilter(cor, min_gap=0.0)
alerts, t = [], 100.0
for i in range(20):
    a = f.update([(560, 60, 720, 220, CLOCK, 0.9), (520, 120, 800, 719, P, 0.9)], t)
    t += 0.04
    if a:
        alerts.append((i, d.COCO[a.cls], a.id))
print("alerts:", alerts)
check("person in corridor alerted exactly once after persistence", len(alerts) == 1 and alerts[0][1] == "person" and alerts[0][0] >= 5)
check("clock never alerted", all(a[1] != "clock" for a in alerts))

# Person leaves corridor -> no longer active (speech validity check would drop/cut it)
pid = alerts[0][2]
for i in range(3):
    f.update([(0, 150, 230, 719, P, 0.9)], t); t += 0.04
check("after leaving, track is no longer active (stale speech dropped)", not f.is_active(pid))

# Tracker ID switch on a stationary object: the alert must stay valid (no false "left corridor")
f4 = d.ObstacleFilter(cor, min_gap=0.0)
a4 = None
for i in range(8):
    a4 = f4.update([(380, 380, 980, 690, COUCH, 0.8)], t) or a4; t += 0.04
f4.tracker.tracks.clear()                 # force the tracker to lose the couch -> new ID next frame
f4.update([(384, 381, 978, 689, COUCH, 0.8)], t); t += 0.04
check("alert stays valid across a tracker ID switch", a4 is not None and f4.is_active(a4.id))

# Stationary couch: alert once; track lost then re-found as a new ID at the same place -> no repeat
f2 = d.ObstacleFilter(cor, min_gap=0.0)
n = 0
for i in range(10):
    n += bool(f2.update([(380, 380, 980, 690, COUCH, 0.8)], t)); t += 0.04
for i in range(15):                       # couch missed long enough for the track to be dropped
    f2.update([], t); t += 0.04
for i in range(10):
    n += bool(f2.update([(385, 382, 975, 688, COUCH, 0.8)], t)); t += 0.04
print("couch alerts:", n, "suppressed:", dict(f2.suppressed))
check("stationary couch re-detected with new track id is not re-announced", n == 1)

# Fix A: a person who leaves the corridor for > 3 s and comes back is announced again
f5 = d.ObstacleFilter(cor, min_gap=0.0)
n = 0
for i in range(10):
    n += bool(f5.update([(520, 120, 800, 719, P, 0.9)], t)); t += 0.04
for i in range(100):                      # 4 s beside the corridor
    n += bool(f5.update([(0, 150, 230, 719, P, 0.9)], t)); t += 0.04
for i in range(10):
    n += bool(f5.update([(520, 120, 800, 719, P, 0.9)], t)); t += 0.04
check("person leaving > 3 s then returning is announced again (2 alerts)", n == 2)

# Fix A: stationary couch continuously present for 70 s is announced only once
f6 = d.ObstacleFilter(cor, min_gap=0.0)
n = 0
for i in range(1750):                     # 70 s at 25 fps
    n += bool(f6.update([(380, 380, 980, 690, COUCH, 0.8)], t)); t += 0.04
check("couch continuously present for 70 s announced once", n == 1)

# Fix B: small object held inside a person box is not a separate obstacle; the person is
PHONE = d.COCO.index("cell phone")
f7 = d.ObstacleFilter(cor, min_gap=0.0)
got = []
for i in range(12):
    a = f7.update([(520, 120, 800, 719, P, 0.9), (600, 460, 650, 550, PHONE, 0.6)], t); t += 0.04
    if a:
        got.append(d.COCO[a.cls])
print("held-object alerts:", got)
check("held can/phone inside person box is not alerted; the person is", got == ["person"])

# Occlusion: bed hidden (not detected) for 5 s, then visible again in place -> not re-announced
BED = d.COCO.index("bed")
f8 = d.ObstacleFilter(cor, min_gap=0.0)
n = 0
for i in range(10):
    n += bool(f8.update([(305, 462, 730, 714, BED, 0.7)], t)); t += 0.04
for i in range(125):                      # 5 s hidden behind someone (bed not detected)
    n += bool(f8.update([], t)); t += 0.04
for i in range(10):
    n += bool(f8.update([(310, 463, 728, 715, BED, 0.7)], t)); t += 0.04
check("bed hidden 5 s then reappearing in place is not re-announced", n == 1)

# Leaving through the image edge: person walks off the side, returns 3 s later -> announced again
f9 = d.ObstacleFilter(cor, min_gap=0.0)
n = 0
for i in range(10):
    n += bool(f9.update([(520, 120, 800, 719, P, 0.9)], t)); t += 0.04
for x in range(520, 1300, 60):            # walks right, ending touching the right image edge
    n += bool(f9.update([(min(x, 1279 - 230), 120, min(x + 280, 1279), 719, P, 0.9)], t)); t += 0.04
for i in range(75):                       # gone for 3 s
    n += bool(f9.update([], t)); t += 0.04
for i in range(10):
    n += bool(f9.update([(520, 120, 800, 719, P, 0.9)], t)); t += 0.04
check("person leaving through image edge and returning is announced again", n == 2)

# Live failure replay (10:55-10:57 log): person walking along the right side, boxes as logged
logged = [(785, 64, 1217, 711), (757, 69, 1191, 712), (748, 97, 1150, 711), (751, 108, 1153, 712),
          (711, 113, 1161, 712), (734, 126, 1107, 712)]
f10 = d.ObstacleFilter(cor)
n = 0
for i in range(1800):                     # ~72 s, cycling through the logged positions with jitter
    b = logged[(i // 40) % len(logged)]
    j = (i % 7) - 3
    n += bool(f10.update([(b[0] + j * 4, b[1], b[2] + j * 4, b[3], P, 0.9)], t)); t += 0.04
check("replayed walk along the right side (logged boxes) gives no alerts", n == 0)

# Hovering on the corridor edge for 60 s: at most one alert (hysteresis + re-alert cooldown)
f11 = d.ObstacleFilter(cor)
n = 0
for i in range(1500):
    b = (640, 120, 1100, 719) if (i // 25) % 2 == 0 else (720, 120, 1180, 719)
    n += bool(f11.update([(b[0], b[1], b[2], b[3], P, 0.9)], t)); t += 0.04
check("object hovering on the corridor edge for 60 s alerts at most once", n <= 1)

# Brief appearance (fewer than 6 of 8 frames) -> no alert
f3 = d.ObstacleFilter(cor, min_gap=0.0)
n = 0
for i in range(4):
    n += bool(f3.update([(520, 120, 800, 719, P, 0.9)], t)); t += 0.04
check("brief 4-frame appearance does not alert", n == 0)
print(f"{sum(c for _, c in results)}/{len(results)} checks passed")
_buildroot.finish(sum(1 for _, c in results if not c))
