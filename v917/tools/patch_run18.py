#!/usr/bin/env python3
"""v9.17 change 18 (owner 26 Nov): bring object names back, safely. Run from the v917 folder.
Device run 05:53: 32 of 39 obstacle warnings came from the depth-geometry layer and 6 from the floor-region rule.
Both have NO label of their own and always said "Obstacle" (detect_demo.py: h_text = ... GENERIC; spoken_text:
cls 80 -> GENERIC). Now such an obstruction takes the label of the detection that covers the same place in the same
frame, under ONE rule used everywhere (warnings and Buddy's scene answer):
  confidence >= default_conf (0.6, ~/safestep/config/label_naming.json) AND class in name_classes (common classes).
Everything else stays "Obstacle" / "an object". Every detection is logged with label and confidence (--label-log)."""


def sub(p, old, new, n=1):
    s = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
    assert s.count(old) == n, (p, old[:70], s.count(old))
    open(p, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))


d = "src/detect_demo.py"
sub(d, '''def spoken_text(labels, cls, label_conf=0.6, agree=0.7, per_class=None, min_frames=0):''',
    '''# --- owner 26 Nov: which classes may be NAMED at all (setting "name_classes" in label_naming.json) ---------------
# Common, rarely confused things. Everything else (and the classes seen wrong with the worn camera: refrigerator,
# umbrella, microwave, oven, cat, dog, suitcase ...) is "Obstacle" / "an object" whatever the confidence.
COMMON_CLASSES = ("person", "chair", "couch", "bed", "dining table", "bench", "backpack", "handbag", "bottle", "cup",
                  "laptop", "tv", "potted plant", "bicycle", "motorcycle", "car", "bus", "truck")


def borrow_label(box, dets, naming):
    """For an obstruction that has NO label of its own (depth-geometry layer, floor-region rule): the label of the
    detection that covers the same place in THIS frame, under the naming rule: confidence >= the threshold
    (per-class if set, else default_conf) and class in name_classes. -> (name, confidence, overlap) or None.
    overlap = shared area / the smaller of the two boxes, must be >= 0.5."""
    try:
        th0 = float(naming.get("default_conf", 0.6))
        per, allowed = naming.get("per_class") or {}, naming.get("name_classes")
        bx1, by1, bx2, by2 = (float(v) for v in box[:4])
        barea = max(1.0, (bx2 - bx1) * (by2 - by1))
        best = None
        for x1, y1, x2, y2, c, cf in dets:
            if c >= 80:
                continue
            name = COCO[c]
            if (allowed is not None and name not in allowed) or cf < float(per.get(name, th0)):
                continue
            inter = max(0.0, min(bx2, x2) - max(bx1, x1)) * max(0.0, min(by2, y2) - max(by1, y1))
            frac = inter / min(barea, max(1.0, (x2 - x1) * (y2 - y1)))
            if frac >= 0.5 and (best is None or cf > best[1]):
                best = (name, float(cf), frac)
        return best
    except Exception:  # noqa: BLE001   a naming helper must never stop a warning
        return None


def covered_by(box, boxes, min_frac=0.5):
    """True if `box` shares at least min_frac of the smaller box's area with one of `boxes`."""
    try:
        bx1, by1, bx2, by2 = (float(v) for v in box[:4])
        barea = max(1.0, (bx2 - bx1) * (by2 - by1))
        for x1, y1, x2, y2 in (tuple(b[:4]) for b in boxes):
            inter = max(0.0, min(bx2, x2) - max(bx1, x1)) * max(0.0, min(by2, y2) - max(by1, y1))
            if inter / min(barea, max(1.0, (x2 - x1) * (y2 - y1))) >= min_frac:
                return True
    except Exception:  # noqa: BLE001
        pass
    return False


def spoken_text(labels, cls, label_conf=0.6, agree=0.7, per_class=None, min_frames=0, allowed=None):''')
sub(d, '''    if len(labels) < min_frames:
        return GENERIC, f"only {len(labels)} frames of label evidence (< {min_frames}); warning not delayed"''',
    '''    if allowed is not None and COCO[cls] not in allowed:
        return GENERIC, f"{COCO[cls]} is not in the list of classes that are named (name_classes)"
    if len(labels) < min_frames:
        return GENERIC, f"only {len(labels)} frames of label evidence (< {min_frames}); warning not delayed"''')
sub(d, '''    naming = {"default_conf": 0.6, "agreement": 0.7, "per_class": {}, "history": LABEL_HISTORY,
              "min_frames": 0}''', '''    naming = {"default_conf": 0.6, "agreement": 0.7, "per_class": {}, "history": LABEL_HISTORY,
              "min_frames": 0, "name_classes": list(COMMON_CLASSES)}''')
sub(d, '''    LABEL_HISTORY = int(naming["history"])
    print(f"naming:''', '''    LABEL_HISTORY = int(naming["history"])
    if naming.get("name_classes") in ("all", None):          # "all" in the settings file: no class list
        naming["name_classes"] = None
    print(f"{ts()} naming classes (name_classes): {naming['name_classes'] or 'ALL'}; an obstruction without its own "
          f"label takes the detector's label of the same place under the same rule", flush=True)
    print(f"naming:''')
sub(d, '''naming["per_class"], naming["min_frames"])''',
    '''naming["per_class"], naming["min_frames"], naming["name_classes"])''', n=3)
sub(d, '''                                    naming["per_class"], naming["min_frames"], naming["name_classes"])
            reason = flt.status.get(alert.id, (True, ""))[1]''',
    '''                                    naming["per_class"], naming["min_frames"], naming["name_classes"])
            if alert.cls == 80:                      # 26 Nov: a floor-region obstacle has no label of its own
                a_bl = borrow_label(alert.box, dets, naming)
                if a_bl:
                    text, why = (f"Possible obstacle: {a_bl[0]}", f"floor region; the detector's label of the "
                                 f"same place: {a_bl[0]} {a_bl[1]:.2f} (overlap {a_bl[2]:.0%})")
            reason = flt.status.get(alert.id, (True, ""))[1]''')
sub(d, '''                        h_text = (guidance_text(GENERIC, where_in_route(hd["box"], corridor, frame.shape[1]))
                                  if args.location_wording else GENERIC)''',
    '''                        # 26 Nov: the depth layer has no label; it said "Obstacle" every time (32 of 39
                        # warnings in the 05:53 run). It takes the detector's label of the same place, under the
                        # naming rule. Urgent warnings keep their fixed words.
                        h_base, h_bl = GENERIC, None
                        if hd["kind"] != "urgent":
                            h_bl = borrow_label(hd["box"], dets, naming)
                            if h_bl:
                                h_base = f"Possible obstacle: {h_bl[0]}"
                        print(f"{ts()} NAME hazard P{hd['ptrack']}: " + (
                            f"{h_bl[0]} {h_bl[1]:.2f} (overlap {h_bl[2]:.0%})" if h_bl else
                            "no detection of a named class at or above the threshold on it -> Obstacle"), flush=True)
                        h_text = (guidance_text(h_base, where_in_route(hd["box"], corridor, frame.shape[1]))
                                  if args.location_wording else h_base)''')
sub(d, '''        if label_log is not None:
            wall = time.strftime("%H:%M:%S") + f".{int((time.time() % 1) * 1000):03d}"''',
    '''        if label_log is not None:
            wall = time.strftime("%H:%M:%S") + f".{int((time.time() % 1) * 1000):03d}"
            for x1_, y1_, x2_, y2_, c_, cf_ in dets:     # 26 Nov: EVERY detection, to tune the threshold
                if c_ < 80:
                    label_log.write(json.dumps({
                        "t": round(mono, 3), "wall": wall, "det": COCO[c_], "conf": round(float(cf_), 3),
                        "box": [int(x1_), int(y1_), int(x2_), int(y2_)],
                        "named": bool((naming["name_classes"] is None or COCO[c_] in naming["name_classes"])
                                      and cf_ >= naming["per_class"].get(COCO[c_], naming["default_conf"]))}) + "\\n")''')
sub(d, '''                        st_["objects"] = (st_.get("objects") or []) + hz.state_objects(frame.shape[1], mono)''',
    '''                        # 26 Nov: a depth-layer thing that is the same place as a tracked object is that
                        # object (not counted twice); the others take a label under the naming rule.
                        hz_objs = [o for o in hz.state_objects(frame.shape[1], mono)
                                   if not (o.get("box") and covered_by(
                                       o["box"], [t.box for t in flt.tracker.tracks if not t.missed]))]
                        for o in hz_objs:
                            o_bl = borrow_label(o["box"], dets, naming) if o.get("box") else None
                            if o_bl:
                                o["name"] = o_bl[0]
                        st_["objects"] = (st_.get("objects") or []) + hz_objs''')

h = "src/hazard_layer.py"
sub(h, '''                        "in_path": True, "alerted": t.warned is not None, "source": "depth"})''',
    '''                        "in_path": True, "alerted": t.warned is not None, "source": "depth",
                        "box": [int(v) for v in b[:4]]})''')

s = "src/supervisor.py"
sub(s, '''    ap.add_argument("--demo-mode", action="store_true",''', '''    ap.add_argument("--label-log", action="store_true",
                    help="owner 26 Nov: the detector logs every detection (label, confidence) to "
                         "<build>/logs/labels_*.jsonl (OFF by default)")
    ap.add_argument("--demo-mode", action="store_true",''')
sub(s, '''                + (["--demo-mode"] if a.demo_mode else [])           # 26 Nov: nothing is added without the flag''',
    '''                + (["--demo-mode"] if a.demo_mode else [])           # 26 Nov: nothing is added without the flag
                + (["--label-log"] if a.label_log else [])''')

r = "src/buddy/responders.py"
sub(r, '''    lab = o.get("name") or o.get("label_raw")
    return None if (not lab or str(lab).startswith("unnamed")) else str(lab)''',
    '''    # later the same day: ONE rule for warnings and for Buddy. "name" is set by the detector only when the
    # naming rule passes (confidence threshold, common class); the raw label alone is not said.
    lab = o.get("name")
    return str(lab) if lab else None''')

t = "src/tests/test_demo_mode.py"
sub(t, '''room = state([obj(None, cx=0.458, dist_m=3.21, label_raw="chair", in_path=False),
              obj("person", "right", cx=0.679), obj(None, "right", cx=0.968, label_raw="chair"),
              obj(None, "right", cx=0.9, label_raw="chair"),''', '''room = state([obj("chair", cx=0.458, dist_m=3.21, in_path=False),
              obj("person", "right", cx=0.679), obj("chair", "right", cx=0.968),
              obj("chair", "right", cx=0.9),''')
sub(t, '''check("D7b on: named by the detector's class label and position, duplicates grouped, no label -> 'object', "
      "distance only where there is a reading",''', '''check("D7b on: named (when the naming rule gave a name) with position, duplicates grouped, no name -> 'object', "
      "distance only where there is a reading; a raw label below the rule is NOT said",''')
sub(t, '''      and R.scene_description(state([obj(None, cx=0.5, label_raw="backpack"), obj(None, "left", cx=0.1,
                                                                                    label_raw="unnamed (depth geometry)")]),
                              NOW, demo=True) == "There is a backpack ahead. There is also an object to your left."''',
    '''      and R.scene_description(state([obj("backpack", cx=0.5), obj(None, "left", cx=0.1, label_raw="umbrella")]),
                              NOW, demo=True) == "There is a backpack ahead. There is also an object to your left."''')
print("patched")
