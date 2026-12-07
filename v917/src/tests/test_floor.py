#!/usr/bin/env python3
"""Offline checks for the floor-obstacle rule (floor/floor_obstacles.py) on synthetic label maps,
plus a check that the demo's alert path is unchanged when --floor is off."""
import os  # noqa: F811
import _buildroot  # v9.2 F7: the build under test
import sys
import numpy as np
sys.path.insert(0, _buildroot.ROOT)
sys.path.insert(0, "/home/athisayacherub/safestep/floor")
import detect_demo as d
import floor_obstacles as fo

W, H = 1280, 720
h, w = 72, 128
cor = d.Corridor("0.30,0.70,0.42,0.58,0.45", W, H)
region = fo.corridor_region(cor.poly, W, H, h, w)
fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond or not info else f"   [{info}]"))
    fails += 0 if cond else 1


def scene():
    """Wall (other) above row 38 (0.53 of image height), floor below: a room seen from waist height."""
    lab = np.full((h, w), fo.FLOOR, np.uint8)
    lab[:38] = fo.OTHER
    return lab


def cands(lab, yolo=(), near=0.6):
    c, info = fo.floor_candidates(lab, region, W, H, yolo, near_frac=near)
    return c, info


# 1. Plain floor with a far wall: wall base at row 30 = 0.42 of image -> too high, no candidate.
c, info = cands(scene())
check("clear floor + far wall line: no candidate", c == [])
check("  ... reason is 'base too high'", any(r[0].startswith("base too high") for r in info))

# 2. Box on the floor in the middle of the corridor, base at row 55 (0.76 of image).
lab = scene(); lab[45:55, 58:70] = fo.OTHER
c, _ = cands(lab)
check("object standing on floor in corridor: one candidate", len(c) == 1 and c[0][4] == fo.CLS_BLOB)
if c:
    x1, y1, x2, y2 = c[0][:4]
    check("  ... box roughly where the object is", 570 <= x1 <= 590 and 690 <= x2 <= 710 and 540 <= y2 <= 560)
    check("  ... corridor assessment says inside", cor.assess(c[0][:4], 0.25, 0.08)[0])

# 3. Same object but beside the corridor (columns 5-15): outside the corridor region -> none.
lab = scene(); lab[45:55, 5:15] = fo.OTHER
c, _ = cands(lab)
check("object beside corridor: no candidate", c == [])

# 4. Non-floor at the very bottom of the image (bed edge / camera's own mount): no floor below.
lab = scene(); lab[64:72, :] = fo.OTHER
c, info = cands(lab)
check("non-floor along image bottom (no floor below it): no candidate", c == [])

# 4b. Object touching the image bottom (closest to the wearer) with floor beside it: candidate.
lab = scene(); lab[58:72, 56:72] = fo.OTHER
c, info = cands(lab)
check("object at the image bottom with floor beside it: candidate", len(c) == 1, info)

# 4c. Non-floor touching the bottom across the whole corridor width AND beyond (bed edge): still none.
lab = scene(); lab[60:72, 20:110] = fo.OTHER
c, info = cands(lab)
check("wide non-floor along the bottom (bed edge / own body): no candidate", c == [], info)

# 5. Unknown (model unsure) region on the floor never creates a candidate.
lab = scene(); lab[45:55, 58:70] = fo.UNKNOWN
c, _ = cands(lab)
check("unknown region on floor: no candidate", c == [])

# 6. Region explained by a YOLO box is left to YOLO.
lab = scene(); lab[45:55, 58:70] = fo.OTHER
c, info = cands(lab, yolo=[(570, 440, 710, 560)])
check("object already boxed by YOLO: no floor candidate", c == [] and any(r[0] == "explained by a YOLO box" for r in info))

# 7. Stairs region on the floor -> stairs candidate.
lab = scene(); lab[45:58, 50:78] = fo.STAIRS
c, _ = cands(lab)
check("stairs region standing on floor: stairs candidate", len(c) == 1 and c[0][4] == fo.CLS_STAIRS)

# 8. Tiny speck of non-floor: ignored.
lab = scene(); lab[50:52, 64:66] = fo.OTHER
c, info = cands(lab)
check("tiny speck: ignored", c == [])

# 9. Camera pointing at wall/ceiling: no floor at all -> nothing stands on floor -> no candidate.
lab = np.full((h, w), fo.OTHER, np.uint8)
c, _ = cands(lab)
check("no floor visible at all: no candidate", c == [])

# 10. Wall close ahead (floor only in the bottom rows, wall base at row 62 = 0.86): candidate.
lab = np.full((h, w), fo.FLOOR, np.uint8); lab[:62] = fo.OTHER
c, _ = cands(lab)
check("wall close ahead (base low in image): candidate 'possible obstacle ahead'", len(c) == 1)

# 11. Through the ObstacleFilter: candidate must persist 6/8 frames, then one alert with right text.
flt = d.ObstacleFilter(cor)
lab = scene(); lab[45:55, 58:70] = fo.OTHER
alerts = []
for i in range(12):
    c, _ = cands(lab)
    a = flt.update(c, 100.0 + i * 0.1)
    if a:
        alerts.append(d.alert_text(a.cls))
check("persistent floor obstacle: exactly one alert", len(alerts) == 1)
check("  ... wording 'Possible obstacle ahead'", alerts == [d.GENERIC])

# 12. Floor candidate alerted, then YOLO names the same object (e.g. "oven"): no second alert.
flt = d.ObstacleFilter(cor)
lab = scene(); lab[45:55, 58:70] = fo.OTHER
alerts = []
for i in range(30):
    c, _ = cands(lab)
    dets = list(c)
    if i >= 10:
        dets.append((575, 300, 705, 552, 69, 0.5))        # YOLO "oven" box around the same object
    a = flt.update(dets, 200.0 + i * 0.1)
    if a:
        alerts.append(d.alert_text(a.cls))
check("same object as floor candidate then YOLO label: announced once", alerts == [d.GENERIC])

# 13. Two different YOLO classes at the same place still behave as before (rule is floor<->YOLO only).
flt = d.ObstacleFilter(cor)
alerts = []
for i in range(30):
    dets = [(560, 300, 720, 600, 56, 0.8)]                  # chair
    if i >= 10:
        dets.append((565, 305, 715, 598, 57, 0.6))         # couch on the same spot
    a = flt.update(dets, 300.0 + i * 0.1 + (2.5 if i >= 10 else 0))
    if a:
        alerts.append(a.cls)
check("YOLO-only behaviour unchanged by the new rule", alerts[:1] == [56])
check("stairs wording", d.alert_text(fo.CLS_STAIRS) == "Possible step or stairs ahead")

# 14-17. Confidence-gated naming (--label-conf 0.6).
check("unsure 'refrigerator' (avg 0.45) -> generic wording",
      d.alert_text(72, 0.45, 0.6) == d.GENERIC)
check("confident person (avg 0.85) -> named", d.alert_text(0, 0.85, 0.6) == "Possible obstacle: person")
check("label_conf 0 -> always named (old behaviour)", d.alert_text(72, 0.45, 0.0) == "Possible obstacle: refrigerator")
check("floor wording unaffected by label_conf", d.alert_text(80, 0.1, 0.6) == d.GENERIC)

# 18. Smoothed confidence: a door flickering 0.42-0.62 as 'refrigerator' stays below 0.6 on average.
flt = d.ObstacleFilter(cor)
alert = None
for i, cf in enumerate([0.42, 0.55, 0.62, 0.48, 0.61, 0.45, 0.58, 0.50, 0.62, 0.44]):
    a = flt.update([(450, 150, 820, 700, 72, cf)], 400.0 + i * 0.1)
    alert = alert or a
check("flickering door detection: alert spoken generically",
      alert is not None and d.alert_text(alert.cls, alert.conf_avg, 0.6) == d.GENERIC)
check("COCO wording unchanged", d.alert_text(0) == "Possible obstacle: person")

print(f"\n{'ALL PASSED' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)

