#!/usr/bin/env python3
"""SafeStep live detection demo with a PRELIMINARY image-based potential-obstacle alert filter.

Camera (MJPEG 1280x720@30, hardware-decoded) -> YOLO11n TensorRT FP16 engine on the GPU
-> boxes, labels, confidence, measured end-to-end FPS on screen for every detection.
Speech is limited to persistent, tracked detections whose image footprint overlaps a configurable
forward "walking corridor" drawn in the image.

This is an interim heuristic, not a safety function:
- The corridor is a fixed region of the IMAGE; it is not a measured or verified walkable path.
- A box's bottom edge is only a rough proxy for where an object meets the floor.
- No distance or height is estimated, no path is declared clear, and no direction is suggested.

Optional --floor (off by default; without it the demo behaves exactly as v3d): also runs a floor
segmentation model (SegFormer-B0, every 2nd frame) and adds unlabelled "possible obstacle ahead"
candidates for non-floor regions standing on the visible floor inside the corridor, plus
"possible step or stairs ahead". Same tracking, persistence, cooldown and stale-speech rules.
Still no distance and no "path clear" claims.

Keys in the window: m = mute/unmute voice, s = stop current speech, q or Esc = quit.
Over SSH: kill -USR1 <pid> toggles mute, kill -USR2 <pid> stops current speech.
"""
import argparse
import collections
import ctypes
import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
import wave

import cv2
import numpy as np
import tensorrt as trt

COCO = ["person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat",
        "traffic light", "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat", "dog",
        "horse", "sheep", "cow", "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella",
        "handbag", "tie", "suitcase", "frisbee", "skis", "snowboard", "sports ball", "kite",
        "baseball bat", "baseball glove", "skateboard", "surfboard", "tennis racket", "bottle",
        "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple", "sandwich", "orange",
        "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch", "potted plant",
        "bed", "dining table", "toilet", "tv", "laptop", "mouse", "remote", "keyboard", "cell phone",
        "microwave", "oven", "toaster", "sink", "refrigerator", "book", "clock", "vase", "scissors",
        "teddy bear", "hair drier", "toothbrush"]
def ts():
    """Wall-clock time with milliseconds for every log line (HH:MM:SS.mmm)."""
    t = time.time()
    return time.strftime("%H:%M:%S", time.localtime(t)) + f".{int((t % 1) * 1000):03d}"


# Classes 80/81 come only from the optional floor segmentation (--floor).
LABELS = COCO + ["obstacle (no label)", "step or stairs"]


GENERIC = "Obstacle ahead"


# v9.1 (owner 2026-11-15): say WHERE the obstruction is, never which way to move. No passable route can be established
# (body clearance needs validated distance), so every obstacle warning asks the wearer to pause.
def where_in_route(box, corridor, frame_w):
    """'ahead' when the base centre is in the middle third of the walking corridor at the base row, else 'left'/'right'."""
    cx, y = 0.5 * (box[0] + box[2]), box[3]
    left, right = corridor.span_at(y) if corridor is not None else (0.0, float(frame_w))
    third = max(1.0, right - left) / 3.0
    if cx < left + third:
        return "left"
    if cx > right - third:
        return "right"
    return "ahead"


class LabHistory:
    """v9.2 P1: recent floor-label maps with their capture time and camera position, so a depth map is paired with
    the labels of the SAME moment (it arrives 0.2-0.5 s after its frame; the newest labels describe a later frame)."""

    def __init__(self, keep_s=2.0, max_dt=0.15, max_px=8.0):
        self.keep_s, self.max_dt, self.max_px = keep_s, max_dt, max_px
        self.items = collections.deque()
        self.matched = self.rejected = 0

    def add(self, t_cap, shift, lab):
        self.items.append((t_cap, (float(shift[0]), float(shift[1])), lab.copy()))
        while self.items and t_cap - self.items[0][0] > self.keep_s:
            self.items.popleft()

    def match(self, t_cap, shift):
        """-> (labels, reason). labels is None when no stored map is from the same moment."""
        if not self.items:
            self.rejected += 1
            return None, "no floor labels stored"
        t, s, lab = min(self.items, key=lambda it: abs(it[0] - t_cap))
        dt, moved = abs(t - t_cap), max(abs(s[0] - shift[0]), abs(s[1] - shift[1]))
        if dt > self.max_dt or moved > self.max_px:
            self.rejected += 1
            return None, f"nearest floor labels are {dt:.2f} s away, camera moved {moved:.0f} px between them"
        self.matched += 1
        return lab, f"floor labels {dt * 1000:.0f} ms from the depth frame, camera moved {moved:.0f} px"


def sensor_speech(sensors, now, said, near_gap=5.0, water_gap=10.0, voice_off=False, retry_gap=0.4, max_retry=3,
                  water_floor=1.5, near_floor=3.0, pending_max=15.0):
    """v9.11 C: what the ESP32 sensors give to say right now -> [(text, key, log line)]. Kept apart from the camera
    warnings (no fusion). A wet water probe first, then every sensor reading closer than its near limit. Unknown,
    stale or disconnected readings give nothing (they are not "clear").
    v9.15 S: the repeat timer follows DELIVERY, not the request. `said` holds, per key (water / sensor label):
      said[key]          when the phrase was last requested in the current episode (absent = not yet)
      said["res:"+key]   speech reports [[request number, status], ...] put there by the caller's on_result
      said["att:"+key]   number of the last request;  said["fail:"+key] consecutive undelivered requests
      said["retry:"+key] an undelivered request may be repeated after retry_gap (at most max_retry in a row)
      said["last:"+key]  last request of the episode that ended (floor against a flickering reading)
    * voice off (text None in the result): the line is only logged, nothing is requested and no timer runs, so the
      warning is due at once when the voice comes back;
    * a request that was not delivered (cut, dropped, failed) does not use up the 5 s / 10 s interval;
    * the reading going away ends the episode: when it comes back it is a new first warning, but not sooner than
      water_floor / near_floor after the last request (bounded, so a flickering reading cannot flood the voice).
    v9.16 D: at most ONE request per key is outstanding. While the last request of a key has not reported a final
    result (it is queued behind other speech, or still playing on a slow voice), no further request is made for that
    key: v9.15 requested again every 5 s / 10 s regardless, so copies of the same urgent phrase piled up in the queue
    and were then spoken back to back. said["out:"+key] = (request number, time). It is kept across episodes (the
    old copy may still be queued when the reading comes back) and released by its final report, or after
    pending_max seconds without one (the Speaker ends any warning playback after 12 s).
    The numbers retry_gap, max_retry, the floors and pending_max are TENTATIVE (chosen, not measured)."""
    out = []
    for ok in [ok for ok in list(said) if ok.startswith("out:")]:              # v9.16 D: release finished requests
        k = ok[4:]
        a, t_req = said[ok]
        if (any(aa == a and st != "started" for aa, st in said.get("res:" + k, []))
                or now - t_req > pending_max):
            del said[ok]
    active = {}
    if sensors.water():
        active["water"] = ("Water detected. Please pause.", "SENSOR WATER (probe wet)", water_gap, water_floor)
    for label, mm in sensors.near():
        active.setdefault(label, (f"Very close, {label} sensor.", f"SENSOR NEAR {label} {mm} mm", near_gap, near_floor))
    for k in [k for k in list(said) if ":" not in k and k not in active]:          # episodes that have ended
        said["last:" + k] = said.pop(k)
        for pre in ("res:", "att:", "retry:", "fail:", "log:"):
            said.pop(pre + k, None)
    for k, (text, log, gap, floor) in active.items():
        final = [st for a, st in said.pop("res:" + k, []) if a == said.get("att:" + k) and st != "started"]
        if final:
            if final[-1] == "completed":
                said["fail:" + k] = 0
                said.pop("retry:" + k, None)
            else:
                said["fail:" + k] = said.get("fail:" + k, 0) + 1
                if said["fail:" + k] <= max_retry:
                    said["retry:" + k] = True
        if voice_off:
            if now - said.get("log:" + k, -1e9) > gap:
                said["log:" + k] = now
                out.append((None, k, log + " (voice off: not requested, no timer used)"))
            continue
        last = said.get(k)
        if last is None:
            due = now - said.get("last:" + k, -1e9) >= floor
        elif said.get("retry:" + k):
            due = now - last >= retry_gap
        else:
            due = now - last > gap
            if due:
                said["fail:" + k] = 0                    # an ordinary repeat starts a fresh count
        if due and ("out:" + k) in said:                  # v9.16 D: the previous copy has not been spoken yet
            due = False
        if due:
            said.pop("retry:" + k, None)
            said[k] = now
            said["seq:"] = said.get("seq:", 0) + 1
            said["att:" + k] = said["seq:"]
            said["out:" + k] = (said["seq:"], now)
            out.append((text, k, log))
    return out


def sensor_still(sensors, key):
    """Is what a queued sensor phrase is about still true (else the phrase is dropped before it starts)?"""
    return sensors.water() if key == "water" else any(lb == key for lb, _ in sensors.near())


def finish_once_started(still_valid):
    """v9.6 K: mark a validity test so that a playback that has STARTED is not cut when the test turns false.
    The test still decides whether a queued phrase is dropped before it starts."""
    still_valid.finish_once_started = True
    return still_valid


def hazard_priority(kind):
    """v9.2 F6: an URGENT hazard decision is spoken at the urgent priority (it interrupts an ordinary warning)."""
    return PRIO_URGENT if kind == "urgent" else PRIO_WARNING


def guidance_text(base, where):
    """'Obstacle ahead' / 'Possible obstacle: chair' / 'Possible step or stairs ahead' + where -> one fixed phrase."""
    if base.startswith("Possible obstacle: "):
        subject = "Possible " + base[len("Possible obstacle: "):]
    elif base.endswith(" ahead"):
        subject = base[:-len(" ahead")]
    else:
        subject = base
    return f"{subject} ahead. Please pause." if where == "ahead" else f"{subject} on your {where}. Please pause."


# --- v9.16.2 --speak-distance (OFF by default; NOT VALIDATED: the camera depth is an estimate) -------------------
DIST_SUBJECTS = ("Obstacle", "Possible chair", "Possible person")     # only these are pre-rendered with a distance
DIST_STEPS = tuple(0.5 * k for k in range(1, 11))                     # 0.5 ... 5.0 m


def distance_words(z, scale=1.0):
    """'about N metres' for a camera depth estimate z (m) times the calibration scale: rounded to 0.5 m, never
    below 0.5 m. '' (nothing is added) when there is no estimate or it is beyond 5 m."""
    try:
        m = float(z) * float(scale)
    except (TypeError, ValueError):
        return ""
    if not (0.0 < m <= 5.0):                      # also false for NaN
        return ""
    h = min(5.0, max(0.5, round(m * 2) / 2.0))
    return "about half a metre" if h == 0.5 else "about 1 metre" if h == 1.0 else f"about {h:g} metres"


def with_distance(text, z, scale, have):
    """'<what> <where>. Please pause.' -> '<what> <where>, about N metres. Please pause.' The longer phrase is used
    ONLY if have(phrase) says its audio is already rendered, so a warning never waits and never changes voice."""
    w = distance_words(z, scale)
    tail = ". Please pause."
    if not w or not text.endswith(tail):
        return text
    cand = text[:-len(tail)] + ", " + w + tail
    try:
        return cand if have(cand) else text
    except Exception:
        return text


def spoken_with_distance(text, z, on, scale, have, kind="new"):
    """The one entry point used by main(). With the flag off (on=False) the text is returned untouched. Urgent
    hazard decisions are never lengthened."""
    if not on or kind == "urgent":
        return text
    return with_distance(text, z, scale, have)


def distance_phrases():
    """Every phrase --speak-distance can speak (pre-rendered at start so that none is rendered while warning)."""
    out = []
    for subject in DIST_SUBJECTS:
        for where in ("ahead", "on your left", "on your right"):
            for m in DIST_STEPS:
                out.append(f"{subject} {where}, {distance_words(m)}. Please pause.")
    return out


# --- v9.17 --guide (OFF by default; NOT VALIDATED: an image rule, see route_guidance.lane_report) ---------------
GUIDE_TAILS = {"left": ". Move left.", "right": ". Move right."}
PAUSE_TAIL = ". Please pause."


def with_guidance(text, side, have):
    """'<what> <where>[, about N metres]. Please pause.' -> '... Move left.' / '... Move right.' when a side was
    chosen. Unchanged without a side, for steps or stairs (never walked around on this evidence), for a phrase that
    does not end in 'Please pause.', or when the longer phrase is not rendered yet (a warning never waits)."""
    if side not in GUIDE_TAILS or not text.endswith(PAUSE_TAIL) or "step or stairs" in text:
        return text
    cand = text[:-len(PAUSE_TAIL)] + GUIDE_TAILS[side]
    try:
        return cand if have(cand) else text
    except Exception:
        return text


def spoken_with_guidance(text, side, on, have, kind="new"):
    """The one entry point used by main(). Flag off -> the same text. Urgent hazard decisions are never changed."""
    if not on or kind == "urgent":
        return text
    return with_guidance(text, side, have)


def guide_phrases(coco=(), with_distance=False):
    """Every phrase --guide can speak, pre-rendered so that none is rendered while warning."""
    out = []
    for subject in ["Obstacle"] + [f"Possible {n}" for n in coco]:
        for where in ("ahead", "on your left", "on your right"):
            for tail in GUIDE_TAILS.values():
                out.append(f"{subject} {where}{tail}")
    if with_distance:
        for p in distance_phrases():
            for tail in GUIDE_TAILS.values():
                out.append(p[:-len(PAUSE_TAIL)] + tail)
    return out


def guide_side(box, where, fs, flt, sensors, frame_w, frame_h):
    """v9.17 --guide: (side or None, lane report) for an obstruction with this box. Never raises."""
    try:
        import route_guidance as rg
        rep = rg.lane_report(fs.lab if fs is not None else None, frame_w, frame_h, box[3],
                             [t.box for t in flt.tracker.tracks if t.missed == 0],
                             [lb for lb, _ in sensors.near()] if sensors is not None else [])
        return rg.choose_side(where, rep), rep
    except Exception as e:  # noqa: BLE001
        return None, {"error": e.__class__.__name__}


def alert_text(cls, conf=1.0, label_conf=0.0):
    """Wording from a single label + confidence (kept for simple callers/tests)."""
    if cls == 80:
        return GENERIC
    if cls == 81:
        return "Possible step or stairs ahead"
    if conf < label_conf:
        return GENERIC
    return f"Possible obstacle: {COCO[cls]}"


# --- owner 26 Nov: which classes may be NAMED at all (setting "name_classes" in label_naming.json) ---------------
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


def spoken_text(labels, cls, label_conf=0.6, agree=0.7, per_class=None, min_frames=0, allowed=None):
    """Naming is decided AFTER the warning is due and never delays it.
    labels: the physical object's recent (label, confidence) history.
    A name is spoken only if the majority label agrees in >= `agree` of the frames AND that
    label's mean confidence reaches its threshold (per-class if configured, else label_conf).
    Otherwise: "Obstacle ahead". Returns (text, reason)."""
    if cls == 80:
        return GENERIC, "floor region, no label"
    if cls == 81:
        return "Possible step or stairs ahead", "floor model: stairs/step"
    if allowed is not None and COCO[cls] not in allowed:
        return GENERIC, f"{COCO[cls]} is not in the list of classes that are named (name_classes)"
    if len(labels) < min_frames:
        return GENERIC, f"only {len(labels)} frames of label evidence (< {min_frames}); warning not delayed"
    votes = collections.Counter(c for c, _ in labels)
    share = votes[cls] / max(1, len(labels))
    confs = [cf for c, cf in labels if c == cls] or [0.0]
    mconf = sum(confs) / len(confs)
    th = (per_class or {}).get(COCO[cls], label_conf)
    others = ",".join(f"{COCO[c]}:{n}" for c, n in votes.most_common() if c != cls and c < 80)
    if share < agree:
        return GENERIC, f"label unstable: {COCO[cls]} in {share:.0%} of {len(labels)} frames ({others})"
    if mconf < th:
        return GENERIC, f"{COCO[cls]} agreed {share:.0%} but mean confidence {mconf:.2f} < {th:.2f}"
    return f"Possible obstacle: {COCO[cls]}", f"{COCO[cls]} agreed {share:.0%}, mean confidence {mconf:.2f}"


# --- Minimal CUDA runtime access through ctypes (no pycuda / cuda-python needed) ---
def load_cudart():
    for name in ("libcudart.so.12", "/usr/local/cuda/lib64/libcudart.so"):
        try:
            return ctypes.CDLL(name)
        except OSError:
            continue
    sys.exit("Could not load libcudart")


cudart = load_cudart()
cudart.cudaGetErrorString.restype = ctypes.c_char_p
H2D, D2H = 1, 2


def ck(err, what):
    if err != 0:
        sys.exit(f"CUDA error {err} in {what}: {cudart.cudaGetErrorString(err)}")


def dmalloc(nbytes):
    p = ctypes.c_void_p()
    ck(cudart.cudaMalloc(ctypes.byref(p), ctypes.c_size_t(nbytes)), "cudaMalloc")
    return p


class TRTDetector:
    def __init__(self, engine_path):
        logger = trt.Logger(trt.Logger.WARNING)
        with open(engine_path, "rb") as f:
            self.engine = trt.Runtime(logger).deserialize_cuda_engine(f.read())
        if self.engine is None:
            sys.exit(f"Failed to load TensorRT engine {engine_path}")
        self.ctx = self.engine.create_execution_context()
        self.stream = ctypes.c_void_p()
        ck(cudart.cudaStreamCreate(ctypes.byref(self.stream)), "cudaStreamCreate")
        self.host, self.dev = {}, {}
        for i in range(self.engine.num_io_tensors):
            name = self.engine.get_tensor_name(i)
            shape = tuple(self.engine.get_tensor_shape(name))
            dtype = trt.nptype(self.engine.get_tensor_dtype(name))
            self.host[name] = np.zeros(shape, dtype=dtype)
            self.dev[name] = dmalloc(self.host[name].nbytes)
            self.ctx.set_tensor_address(name, self.dev[name].value)
            if self.engine.get_tensor_mode(name) == trt.TensorIOMode.INPUT:
                self.inp = name
            else:
                self.out = name
        self.in_h, self.in_w = self.host[self.inp].shape[2:]

    def infer(self, chw):
        np.copyto(self.host[self.inp], chw[None])
        src = self.host[self.inp]
        ck(cudart.cudaMemcpyAsync(self.dev[self.inp], src.ctypes.data_as(ctypes.c_void_p),
                                  ctypes.c_size_t(src.nbytes), H2D, self.stream), "H2D")
        if not self.ctx.execute_async_v3(self.stream.value):
            sys.exit("TensorRT execute failed")
        dst = self.host[self.out]
        ck(cudart.cudaMemcpyAsync(dst.ctypes.data_as(ctypes.c_void_p), self.dev[self.out],
                                  ctypes.c_size_t(dst.nbytes), D2H, self.stream), "D2H")
        ck(cudart.cudaStreamSynchronize(self.stream), "sync")
        return dst


def letterbox(img, w, h):
    ih, iw = img.shape[:2]
    s = min(w / iw, h / ih)
    nw, nh = int(round(iw * s)), int(round(ih * s))
    px, py = (w - nw) // 2, (h - nh) // 2
    canvas = np.full((h, w, 3), 114, dtype=np.uint8)
    canvas[py:py + nh, px:px + nw] = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
    chw = canvas[:, :, ::-1].transpose(2, 0, 1).astype(np.float32) / 255.0
    return np.ascontiguousarray(chw), s, px, py


def postprocess(out, s, px, py, conf_th, iou_th, frame_w, frame_h):
    p = out[0].T                                   # (8400, 84): cx, cy, w, h, 80 class scores
    scores = p[:, 4:]
    cls = scores.argmax(1)
    conf = scores[np.arange(len(cls)), cls]
    keep = conf >= conf_th
    if not keep.any():
        return []
    b, cls, conf = p[keep, :4], cls[keep], conf[keep]
    x1 = (b[:, 0] - b[:, 2] / 2 - px) / s
    y1 = (b[:, 1] - b[:, 3] / 2 - py) / s
    bw, bh = b[:, 2] / s, b[:, 3] / s
    boxes = np.stack([x1, y1, bw, bh], 1)
    idx = cv2.dnn.NMSBoxesBatched(boxes.tolist(), conf.tolist(), cls.tolist(), conf_th, iou_th)
    dets = []
    for i in np.array(idx).flatten():
        x, y, w, h = boxes[i]
        x1c, y1c = max(0, int(x)), max(0, int(y))
        x2c, y2c = min(frame_w - 1, int(x + w)), min(frame_h - 1, int(y + h))
        dets.append((x1c, y1c, x2c, y2c, int(cls[i]), float(conf[i])))
    return dets


def iou(a, b):
    ix1, iy1, ix2, iy2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


# --- Walking corridor (image region) ---
class Corridor:
    """Trapezoid in normalised image coordinates: bottom edge at the image bottom from bl to br,
    top edge at height `top` (fraction of image height from the top) from tl to tr."""

    def __init__(self, spec, frame_w, frame_h):
        bl, br, tl, tr, top = (float(v) for v in spec.split(","))
        self.w, self.h = frame_w, frame_h
        self.bl, self.br, self.tl, self.tr, self.top = bl, br, tl, tr, top
        self.y_top = top * frame_h
        self.poly = np.array([[bl * frame_w, frame_h - 1], [br * frame_w, frame_h - 1],
                              [tr * frame_w, self.y_top], [tl * frame_w, self.y_top]], np.int32)

    def span_at(self, y):
        """Corridor's left/right x at image row y (y >= y_top)."""
        t = (y - self.y_top) / max(1.0, (self.h - 1) - self.y_top)   # 0 at top edge, 1 at bottom
        t = min(1.0, max(0.0, t))
        left = (self.tl + (self.bl - self.tl) * t) * self.w
        right = (self.tr + (self.br - self.tr) * t) * self.w
        return left, right

    def assess(self, box, min_overlap, min_height_frac, was_inside=False, full_cover=0.6, stay_cover=0.15):
        """Return (in_corridor, reason). Geometry only: where the box's base sits and how much of the
        corridor width it covers at that row. The class label is not used here.

        Enter: base centre inside the corridor and coverage >= min_overlap, or coverage >= full_cover.
        Stay (hysteresis, was_inside=True): base centre inside, or coverage >= stay_cover."""
        x1, y1, x2, y2 = box
        if (y2 - y1) < min_height_frac * self.h:
            return False, "too small"
        if y2 < self.y_top:
            return False, "bottom edge above corridor (e.g. wall-mounted)"
        left, right = self.span_at(y2)
        width = max(1.0, right - left)
        frac = max(0.0, min(x2, right) - max(x1, left)) / width
        centre_in = left <= (x1 + x2) / 2 <= right
        if was_inside:
            if centre_in or frac >= stay_cover:
                return True, f"covers {frac:.0%} of corridor width at its base"
            return False, f"beside corridor (covers {frac:.0%}, base centre outside)"
        if (centre_in and frac >= min_overlap) or frac >= full_cover:
            return True, f"covers {frac:.0%} of corridor width at its base"
        why = "base centre outside" if not centre_in else "too little overlap"
        return False, f"beside corridor (covers {frac:.0%}, {why})"


class MotionEstimator:
    """Global image shift between consecutive frames (camera turn/tilt), by phase correlation on a
    small grey image (~1-2 ms). Returns (dx, dy, response) in full-frame pixels; dx > 0 means the
    picture content moved right. Low-confidence or implausible shifts are reported as 0."""

    def __init__(self, frame_w, frame_h, w=160, h=90, min_response=0.05, max_px=250):
        self.w, self.h, self.sx, self.sy = w, h, frame_w / w, frame_h / h
        self.win = cv2.createHanningWindow((w, h), cv2.CV_32F)
        self.prev, self.min_response, self.max_px = None, min_response, max_px

    def update(self, frame):
        g = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (self.w, self.h),
                       interpolation=cv2.INTER_AREA).astype(np.float32)
        if self.prev is None:
            self.prev = g
            return 0.0, 0.0, 0.0
        (dx, dy), resp = cv2.phaseCorrelate(self.prev, g, self.win)
        self.prev = g
        dx, dy = dx * self.sx, dy * self.sy
        if resp < self.min_response or abs(dx) > self.max_px or abs(dy) > self.max_px:
            return 0.0, 0.0, resp
        return dx, dy, resp


class HealthMonitor:
    """Detects conditions in which SafeStep CANNOT see hazards and says so: silence must never mean
    'nothing ahead' when the camera is not working. Thresholds from the 2026-11-11 recordings:
    real scenes had brightness p1 82 and contrast (std) p1 55; a still camera still changes by
    0.6-0.75 grey levels per frame (sensor noise), so a frozen image changes by ~0."""

    MESSAGES = {"lost": "Camera disconnected", "blocked": "Camera blocked or too dark",
                "glare": "Camera blinded by light", "frozen": "Camera image frozen",
                "slow": "SafeStep is running slowly"}

    def __init__(self, hold_s=1.5, repeat_s=20.0, dark=35.0, flat_std=12.0, bright=225.0,
                 frozen_diff=0.05, min_fps=8.0, slow_hold_s=3.0):
        self.hold_s, self.repeat_s, self.slow_hold_s = hold_s, repeat_s, slow_hold_s
        self.dark, self.flat_std, self.bright = dark, flat_std, bright
        self.frozen_diff, self.min_fps = frozen_diff, min_fps
        self.since, self.announced, self.prev = {}, {}, None
        self.last_stats = (0.0, 0.0, 0.0)

    def problems(self, frame, fps):
        found = set()
        if frame is None:
            self.prev = None
            return {"lost"}
        g = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (160, 90),
                       interpolation=cv2.INTER_AREA).astype(np.float32)
        mean, std = float(g.mean()), float(g.std())
        diff = float(np.abs(g - self.prev).mean()) if self.prev is not None else 99.0
        self.prev = g
        self.last_stats = (mean, std, diff)
        if mean > self.bright:
            found.add("glare")
        elif mean < self.dark or std < self.flat_std:
            found.add("blocked")
        elif diff < self.frozen_diff:      # only judged on a textured image (flat images never change)
            found.add("frozen")
        if fps and fps < self.min_fps:
            found.add("slow")
        return found

    def update(self, frame, now, fps=None):
        """Returns a list of ('problem'|'recovered', name, message) events to announce/log."""
        found = self.problems(frame, fps)
        events = []
        for p in found:
            start = self.since.setdefault(p, now)
            hold = self.slow_hold_s if p == "slow" else self.hold_s
            if now - start >= hold and now - self.announced.get(p, -1e9) >= self.repeat_s:
                self.announced[p] = now
                events.append(("problem", p, self.MESSAGES[p]))
        for p in list(self.since):
            if p not in found:
                del self.since[p]
                if p in self.announced:
                    del self.announced[p]
                    events.append(("recovered", p, "Camera working again" if p != "slow" else "SafeStep speed normal"))
        return events

    def active(self):
        return sorted(p for p in self.since if p in self.announced)


class SensorMonitor:
    """Reads the ESP32 state published by esp32/sensor_feed.py (/dev/shm/safestep_sensors.json) and
    judges every ToF sensor for FRESHNESS (age of its last reading on the shared monotonic clock),
    VALIDITY (a positive distance with health OK) and the whole link for DISCONNECTION.
    A reading that is missing, stale, invalid or -1 is UNKNOWN: it never means "nothing there".
    Sensor values are kept SEPARATE from camera warnings (no fusion) until alignment is verified.
    The ESP32's own buzzer keeps working independently; nothing here controls it."""

    STATE_TEXT = {"ok": "ok", "no_target": "no reading", "stale": "stale", "fault": "fault",
                  "disconnected": "disconnected"}

    def __init__(self, path="/dev/shm/safestep_sensors.json", fresh_s=1.5, disc_s=3.0, near_mm=300,
                 read_every_s=0.2):
        self.path, self.fresh_s, self.disc_s, self.near_mm = path, fresh_s, disc_s, near_mm
        self.read_every_s, self.last_read = read_every_s, -1e9
        self.raw = None
        self.sensors = {}            # "1".."4" -> dict(label, mm, state, age)
        self.link = "disconnected"   # ok | stale | disconnected
        self.link_why = "no data yet"
        self.alert = None

    def update(self, now):
        if now - self.last_read < self.read_every_s:
            return self.snapshot()
        self.last_read = now
        try:
            with open(self.path) as f:
                self.raw = json.load(f)
        except (OSError, ValueError):
            self.raw = None
        return self.evaluate(self.raw, now)

    def evaluate(self, st, now):
        """Pure function of the published state and the current monotonic time (unit-testable)."""
        if not st:
            self.link, self.link_why = "disconnected", "no sensor feed running (no state file)"
        elif not st.get("connected"):
            self.link, self.link_why = "disconnected", "ESP32 USB link down"
        else:
            last = st.get("last_line_mono")
            age = None if last is None else now - last
            if age is None or age > self.disc_s:
                self.link, self.link_why = "disconnected", f"no data for {age if age is not None else 0:.1f} s"
            elif age > self.fresh_s:
                self.link, self.link_why = "stale", f"last data {age:.1f} s ago"
            else:
                self.link, self.link_why = "ok", ""
        self.alert = st.get("alert") if st else None
        # v9.11 C: the water probe (feed: water 1 / alert WATER). Only with a live link: stale data says nothing.
        self.wet = bool(st) and self.link == "ok" and (st.get("water") == 1 or st.get("alert") == "WATER")
        self.sensors = {}
        for k, s in ((st or {}).get("sensors") or {}).items():
            age = None if s.get("mono") is None else now - s["mono"]
            if self.link == "disconnected":
                state = "disconnected"
            elif age is None or age > self.fresh_s:
                state = "stale"
            elif s.get("health") in ("ERR", "MUX", "NOI"):
                state = "fault"
            elif s.get("mm", -1) > 0 and s.get("health") == "OK":
                state = "ok"
            else:
                state = "no_target"   # valid link, but no usable distance: UNKNOWN, not clear
            self.sensors[k] = {"label": s.get("label", k), "mm": s.get("mm", -1) if state == "ok" else None,
                               "state": state, "age": age}
        return self.snapshot()

    def snapshot(self):
        return {"link": self.link, "why": self.link_why, "sensors": self.sensors, "alert": self.alert}

    def near(self):
        """Fresh, valid readings closer than near_mm: (label, mm). Separate from camera warnings."""
        return [(s["label"], s["mm"]) for s in self.sensors.values()
                if s["state"] == "ok" and s["mm"] is not None and s["mm"] < self.near_mm]

    def water(self):
        """v9.11 C: True while the ESP32 reports its water probe wet over a live link. False is NOT "dry ground":
        the probe senses only where it touches, and no data means unknown."""
        return bool(getattr(self, "wet", False))

    def problems(self):
        """Degraded-mode reasons as {stable key: text}. The key never contains changing numbers, so a
        problem that lasts is one problem (a changing 'no data for N s' text made it flip-flop and repeat
        the spoken warning every few seconds, seen live 2026-11-12 11:15)."""
        if self.link != "ok":
            return {f"sensors:{self.link}": f"distance sensors {self.link} ({self.link_why})"}
        bad = sorted(f"{s['label']} {self.STATE_TEXT[s['state']]}" for s in self.sensors.values()
                     if s["state"] in ("fault", "stale"))
        return {"sensors:partial:" + ",".join(bad): f"distance sensor {', '.join(bad)}"} if bad else {}


class DegradedManager:
    """Announces degraded-mode problems once, and their recovery once.
    Problems are {stable key: text}. A problem must last new_hold s before it is announced and be gone
    for gone_hold s before "working again" is announced. Keys of the same component (e.g. sensors
    'disconnected' -> 'stale' during a re-plug) replace each other silently. Fixes the flip-flopping
    and dropped recovery message seen live on 2026-11-12 11:15."""

    def __init__(self, speaker, new_hold=0.5, gone_hold=1.0, reminder_s=60.0, known=None, log=print):
        self.speaker, self.new_hold, self.gone_hold, self.reminder_s = speaker, new_hold, gone_hold, reminder_s
        self.active = dict(known or {})
        self.pending, self.leaving = {}, {}
        self.last_remind = time.monotonic()
        self.log = log

    @staticmethod
    def component(key):
        if key.startswith("sensors:"):
            return "distance sensors"
        return key.split(":")[0]

    def _say(self, text, priority, valid=None):
        if self.speaker is not None:
            self.speaker.say(text, priority=priority, still_valid=valid or (lambda: True))

    def update(self, now, cur):
        for k, text in cur.items():
            self.leaving.pop(k, None)
            if k in self.active:
                self.active[k] = text
                continue
            same = [o for o in self.active if self.component(o) == self.component(k)]
            if same:                                  # same component, new detail: replace silently
                for o in same:
                    self.active.pop(o)
                    self.leaving.pop(o, None)
                self.active[k] = text
                self.log(f"{ts()} DEGRADED (changed): {text}")
                continue
            first = self.pending.setdefault(k, now)
            if now - first >= self.new_hold:
                self.pending.pop(k)
                self.active[k] = text
                self.log(f"{ts()} DEGRADED: {text}")
                comp = self.component(k)
                self._say(f"Warning: {comp} not working.", PRIO_WARNING,
                          lambda c=comp: any(self.component(o) == c for o in self.active))
                self.last_remind = now
        for k in list(self.pending):
            if k not in cur:
                self.pending.pop(k)
        for k in list(self.active):
            if k in cur:
                continue
            first = self.leaving.setdefault(k, now)
            if now - first >= self.gone_hold:
                self.leaving.pop(k)
                text = self.active.pop(k)
                self.log(f"{ts()} RECOVERED: {text}")
                self._say(f"{self.component(k).capitalize()} working again.", PRIO_STATUS)
        if self.active and now - self.last_remind >= self.reminder_s:
            self.last_remind = now
            self.log(f"{ts()} DEGRADED reminder: {sorted(self.active.values())}")
            self._say("SafeStep is not fully working.", PRIO_STATUS)
        return sorted(self.active.values())


class AudioWatch:
    """Checks every few seconds (background thread, so the main loop never waits) that a usable audio
    output is the default: it exists and is not the dev kit's analog output, which has no speaker.
    It cannot hear garbled audio (seen on HDMI 2026-11-11); that remains undetected."""

    def __init__(self, every_s=5.0, prefer=None, bt_device=None, reconnect_s=15.0, start=True, run=None,
                 volume_pct=None):
        self.every_s, self.prefer = every_s, prefer
        # v7.5 (owner 2026-11-13: "Keep WILLEN at my preferred 80 %, including after reconnection"; WILLEN came back
        # at 82 %): set at start-up and after every reconnection only, so the speaker's own buttons still work.
        self.volume_pct, self.volume_sets, self._was_ok_sink = volume_pct, 0, None
        self.sink, self.ok, self.why = None, None, "not checked yet"
        # v7.5: if the preferred Bluetooth speaker is missing, ask BlueZ to reconnect the already-paired device
        # (no pairing, no settings change); when its sink returns, make it the default output again.
        self.bt_device, self.reconnect_s, self.last_try = bt_device, reconnect_s, -1e9
        self.reconnects = 0
        self._sp = run or subprocess.run
        self.running = True
        if start:
            threading.Thread(target=self._run, daemon=True).start()

    def recover(self, now=None):
        """One recovery step while not ok. Returns a short description of what was tried (or None)."""
        now = time.monotonic() if now is None else now
        if not self.prefer:
            return None
        try:
            sinks = self._sp(["pactl", "list", "short", "sinks"], capture_output=True, text=True,
                             timeout=3).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        want = [ln.split("\t")[1] for ln in sinks.splitlines() if "\t" in ln and self.prefer in ln.split("\t")[1]]
        if want:                                       # it is back but not the default: switch to it
            self._sp(["pactl", "set-default-sink", want[0]], capture_output=True, timeout=3)
            return f"default output set to {want[0]}"
        if self.bt_device and now - self.last_try >= self.reconnect_s:
            self.last_try = now
            self.reconnects += 1
            try:
                self._sp(["bluetoothctl", "connect", self.bt_device], capture_output=True, text=True, timeout=12)
            except (OSError, subprocess.SubprocessError):
                pass
            return f"asked Bluetooth to reconnect {self.bt_device} (try {self.reconnects})"
        return None

    def check(self):
        try:
            sink = subprocess.run(["pactl", "get-default-sink"], capture_output=True, text=True,
                                  timeout=3).stdout.strip()
            sinks = subprocess.run(["pactl", "list", "short", "sinks"], capture_output=True, text=True,
                                   timeout=3).stdout
        except (OSError, subprocess.SubprocessError) as e:
            return None, False, f"audio system not reachable ({e.__class__.__name__})"
        if not sink or sink not in sinks:
            return sink, False, "no audio output available"
        if "analog-stereo" in sink and "platform-sound" in sink:
            return sink, False, "audio is going to the Jetson's analog output (no speaker attached)"
        if self.prefer and self.prefer not in sink:
            return sink, False, f"preferred output '{self.prefer}' not active (using {sink})"
        return sink, True, ""

    def apply_volume(self):
        """Set the preferred volume on the current (ok) output, once per start-up / reconnection."""
        if self.volume_pct is None or not self.ok or not self.sink or self.sink == self._was_ok_sink:
            return None
        try:
            self._sp(["pactl", "set-sink-volume", self.sink, f"{int(self.volume_pct)}%"], capture_output=True,
                     timeout=3)
        except (OSError, subprocess.SubprocessError):
            return None
        self._was_ok_sink = self.sink
        self.volume_sets += 1
        return f"volume set to {int(self.volume_pct)} % on {self.sink}"

    def _run(self):
        while self.running:
            self.sink, self.ok, self.why = self.check()
            if self.ok is False:
                self._was_ok_sink = None                # gone: set the volume again when it is back
            what = self.apply_volume()
            if what:
                print(f"{ts()} AUDIO: {what}", flush=True)
            if self.ok is False:
                what = self.recover()
                if what:
                    print(f"{ts()} AUDIO RECOVERY: {self.why} -> {what}", flush=True)
                    self.sink, self.ok, self.why = self.check()
            time.sleep(self.every_s if self.ok else 2.0)


class FrameRecorder:
    """Saves raw camera frames + timestamps on a background thread (drops frames rather than slowing
    the demo), so a session can be replayed offline through the same pipeline."""

    def __init__(self, folder, quality=85, max_queue=8, lossless=False):
        os.makedirs(folder, exist_ok=True)
        self.folder, self.quality, self.lossless = folder, quality, lossless
        # v7.6b DEV: lossless PNG (exact detector inputs) needs a deeper queue and two writers. The frame list is
        # written here, in processing order; a frame that could not be queued is listed as DROPPED.
        self.q = queue.Queue(maxsize=96 if lossless else max_queue)
        self.index = self.dropped = 0
        self.index_file = open(os.path.join(folder, "frames.txt"), "w", buffering=1)
        self.index_file.write("# file host_monotonic_s wall_clock\n")
        self.threads = [threading.Thread(target=self._run, daemon=True) for _ in range(2 if lossless else 1)]
        for th in self.threads:
            th.start()

    def add(self, frame, mono):
        wall = time.strftime("%H:%M:%S") + f".{int((time.time() % 1) * 1000):03d}"
        name = f"{self.index:06d}.{'png' if self.lossless else 'jpg'}"
        try:
            self.q.put_nowait((name, frame.copy()))
            self.index_file.write(f"{name} {mono:.4f} {wall}\n")
        except queue.Full:
            self.dropped += 1
            self.index_file.write(f"# DROPPED {name} {mono:.4f} {wall}\n")
        self.index += 1

    def _run(self):
        while True:
            item = self.q.get()
            if item is None:
                return
            name, frame = item
            params = [cv2.IMWRITE_PNG_COMPRESSION, 1] if self.lossless else [cv2.IMWRITE_JPEG_QUALITY, self.quality]
            cv2.imwrite(os.path.join(self.folder, name), frame, params)

    def close(self):
        for _ in self.threads:
            self.q.put(None)
        for th in self.threads:
            th.join(timeout=60)
        self.index_file.close()


# --- Simple IoU tracker ---
LABEL_HISTORY = 15          # frames of (label, confidence) kept per physical object


def majority(labels):
    """Most frequent label in the history; ties go to the most recent of the tied labels."""
    counts = collections.Counter(c for c, _ in labels)
    best = max(counts.values())
    for c, _ in reversed(labels):
        if counts[c] == best:
            return c


class Track:
    __slots__ = ("id", "cls", "box", "conf", "conf_avg", "labels", "hits", "missed", "inside",
                 "alerted", "first_seen", "last_in", "last_alert", "evidence")

    def __init__(self, tid, cls, box, conf, window):
        self.id, self.cls, self.box, self.conf = tid, cls, box, conf
        self.conf_avg = conf
        self.labels = collections.deque([(cls, conf)], maxlen=LABEL_HISTORY)
        self.hits, self.missed = 1, 0
        self.inside = collections.deque(maxlen=window)
        self.alerted = False
        self.first_seen = time.monotonic()
        self.last_in = None                # last time this track was seen inside the corridor
        self.last_alert = -1e9             # last time this track was announced
        self.evidence = collections.deque(maxlen=64)   # v7.6: (time, inside) for DETECTED frames only


class Tracker:
    """IoU tracker that follows the PHYSICAL object even when the detector's label flickers
    (e.g. a door seen as 'refrigerator' then 'tv'): pass 1 matches same-label boxes (IoU > iou_th),
    pass 2 lets a still-unmatched track take a different-label box at the same place
    (IoU > cross_iou). Floor-segmentation classes (>= 80) never cross-match YOLO classes.
    The track's label (t.cls) is the majority of its recent label history, so a flicker neither
    restarts the persistence count (no delayed warning) nor renames it instantly."""

    def __init__(self, window, iou_th=0.3, max_missed=10, cross_iou=0.5, revive_frames=30, revive_iou=0.5,
                 uncertain_px=80.0, still_deadband_px=2.0):
        self.window, self.iou_th, self.max_missed, self.cross_iou = window, iou_th, max_missed, cross_iou
        self.tracks, self.next_id = [], 1
        # v7.6 DEV (2026-11-13, why_new_track.py on the owner's pillow test): every new track for the same pillow
        # came from a DELETED track (no detection for > max_missed frames), never from a label change. A
        # detection that appears within revive_frames (about 2 s) where a track was lost, overlapping it by more
        # than revive_iou, continues THAT track - any label, YOLO or floor model - so its confirmation history,
        # "already alerted" state and memory id are kept. Two objects side by side do not overlap: never merged.
        self.revive_frames, self.revive_iou = revive_frames, revive_iou
        self.lost = []                       # [track, frame number when it was dropped, camera motion since (px)]
        self.frame_no, self.revived = 0, 0
        # v7.6b (owner 2026-11-13, walk 11:27:18: #165 revived after the camera moved 682 px, carrying "already
        # warned"): a match after the camera moved more than uncertain_px (the filter's camera-turn threshold;
        # per-frame motion below still_deadband_px is still-camera noise) is UNCERTAIN: it gets a NEW identity -
        # it does not inherit "already warned" or the memory id - and keeps only the detection evidence.
        self.uncertain_px, self.still_deadband_px = uncertain_px, still_deadband_px
        self.uncertain = 0
        self.revive_log = []                 # (frame, old id, new id, iou, camera px, carried alerted)

    def update(self, dets, shift=(0.0, 0.0)):
        step = abs(shift[0]) + abs(shift[1])
        if step > self.still_deadband_px:
            for e in self.lost:
                e[2] += step
        unmatched = list(range(len(dets)))
        matched = {}
        for cross in (False, True):
            for t in self.tracks:
                if t.id in matched:
                    continue
                best, best_iou = None, (self.cross_iou if cross else self.iou_th)
                for j in unmatched:
                    d = dets[j]
                    if cross:
                        if d[4] == t.cls or (d[4] >= 80) != (t.cls >= 80):
                            continue
                    elif d[4] != t.cls:
                        continue
                    v = iou(t.box, d[:4])
                    if v > best_iou:
                        best, best_iou = j, v
                if best is not None:
                    matched[t.id] = best
                    unmatched.remove(best)
        for t in self.tracks:
            if t.id not in matched:
                t.missed += 1
                t.inside.append(False)
            else:
                d = dets[matched[t.id]]
                t.box, t.conf, t.hits, t.missed = d[:4], d[5], t.hits + 1, 0
                t.conf_avg = 0.7 * t.conf_avg + 0.3 * d[5]       # smoothed confidence (any label)
                t.labels.append((d[4], d[5]))
                t.cls = majority(t.labels)
        self.frame_no += 1
        self.lost = [e for e in self.lost if self.frame_no - e[1] <= self.revive_frames]
        for j in unmatched:
            d = dets[j]
            best, best_v = None, self.revive_iou
            for k, (lt, _, _) in enumerate(self.lost):
                v = iou(lt.box, d[:4])
                if v > best_v:
                    best, best_v = k, v
            if best is not None and self.lost[best][2] > self.uncertain_px:
                # v7.6b: uncertain (camera turned during the gap) -> new identity, evidence only
                old, _, moved = self.lost.pop(best)
                t = Track(self.next_id, d[4], d[:4], d[5], self.window)
                self.next_id += 1
                t.evidence.extend(old.evidence)
                self.tracks.append(t)
                self.uncertain += 1
                self.revive_log.append((self.frame_no, old.id, t.id, round(best_v, 2), round(moved), False))
                continue
            if best is not None:                       # v7.6: same place, short gap, camera steady -> same object
                t, _, moved = self.lost.pop(best)
                self.revive_log.append((self.frame_no, t.id, t.id, round(best_v, 2), round(moved), t.alerted))
                t.box, t.conf, t.hits, t.missed = d[:4], d[5], t.hits + 1, 0
                t.conf_avg = 0.7 * t.conf_avg + 0.3 * d[5]
                t.labels.append((d[4], d[5]))
                t.cls = majority(t.labels)
                self.tracks.append(t)
                self.revived += 1
                continue
            self.tracks.append(Track(self.next_id, d[4], d[:4], d[5], self.window))
            self.next_id += 1
        self.lost += [[t, self.frame_no, 0.0] for t in self.tracks if t.missed > self.max_missed]
        if len(self.revive_log) > 200:
            self.revive_log = self.revive_log[-100:]
        self.tracks = [t for t in self.tracks if t.missed <= self.max_missed]
        return [t for t in self.tracks if t.missed == 0]


def contained(inner, outer):
    """Fraction of `inner` box area lying inside `outer`."""
    ix1, iy1 = max(inner[0], outer[0]), max(inner[1], outer[1])
    ix2, iy2 = min(inner[2], outer[2]), min(inner[3], outer[3])
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    area = max(1, (inner[2] - inner[0]) * (inner[3] - inner[1]))
    return inter / area


class ObstacleFilter:
    """Decides which tracked detections become spoken 'possible obstacle' alerts.

    An object in the corridor is announced once. It can be announced again only after it was seen
    LEAVING: detected outside the corridor for `gone_s` seconds, or last seen at the image edge.
    If it merely disappears in place (hidden behind something, or a missed detection) it is
    remembered for `memory_s` seconds, and reappearing at the same place stays quiet.
    """

    def __init__(self, corridor, need=6, window=8, min_gap=1.0, gone_s=2.0, memory_s=60.0,
                 memory_iou=0.4, min_overlap=0.25, min_height=0.08, contain_th=0.7, edge=0.02,
                 realert_s=10.0, repeat_window=60.0, turn_px=80.0, reid_sim=0.85, reid_size_ratio=2.5,
                 reid_max_extra_px=200.0, still_deadband_px=2.0, still_max_s=600.0, persist_s=1.5,
                 evidence_near_frac=0.6):
        self.persist_s = persist_s           # v7.6: window for gap-tolerant confirmation
        self.prio_hook = None                # v7.8 DEV: shadow depth prioritisation (logs only)
        self.prio_apply = False              # v7.8 DEV: True ONLY in replays (counterfactual check)
        self.evidence_near_frac = evidence_near_frac   # v7.6c: evidence rule only for objects with a near base
        # v7.2 stationary repeat fix: an alerted object is no longer forgotten after memory_s (60 s) while
        # the camera has NOT moved since it was last seen (a sporadically detected dressing table was
        # re-announced after 73 s of standing still, locked walk 11:30:33). "Moved" counts only per-frame
        # shifts above still_deadband_px: on development footage a still camera measures 0.6-1.0 px of
        # phase-correlation noise per frame (~10 px/s), which would otherwise look like a turn within
        # 8 s. Hard limit still_max_s. A real turn or walking (> turn_px of motion) restores the 60 s rule.
        self.still_deadband_px, self.still_max_s = still_deadband_px, still_max_s
        self.recent = []                   # alerted objects (box, motion since seen, appearance) for re-id + logging
        self.repeat_window, self.turn_px, self.reid_sim = repeat_window, turn_px, reid_sim
        self.reid_size_ratio, self.reid_max_extra_px = reid_size_ratio, reid_max_extra_px
        self.frame = None
        self.reid_log = []                 # (time, track id, why) of suppressed re-sightings, for logging
        self.decision = {}                 # track id -> why it was / was not a candidate this frame
        self.suppress_log = []             # (time, track id, label, why) every time a NEW track is suppressed
        self.last_repeat = ("new", "")
        self.corridor, self.need, self.window = corridor, need, window
        self.min_gap, self.gone_s, self.memory_s, self.memory_iou = min_gap, gone_s, memory_s, memory_iou
        self.realert_s = realert_s
        self.min_overlap, self.min_height, self.contain_th = min_overlap, min_height, contain_th
        self.edge = edge
        self.tracker = Tracker(window)
        self.memory = []                   # [cls, box, last_seen_in_corridor, track_id, moved_px] of alerted objects
        self.out_since = {}                # track id -> time it was first seen outside the corridor
        self.last_alert = 0.0
        self.active_ids = set()            # tracks currently inside the corridor (read by speech thread)
        self.active_boxes = []             # (cls, box) of those tracks, for ID-switch-tolerant checks
        self.alert_last = {}               # alerted track id -> (cls, last box seen in corridor)
        self.status = {}                   # track id -> (inside, reason) for drawing
        self.suppressed = collections.Counter()

    @staticmethod
    def _base_close(a, b):
        """Bases (bottom-centre points) close relative to the boxes' size: tolerates the box growing
        or changing shape as the wearer walks closer or a floor region's outline changes."""
        wmax = max(a[2] - a[0], b[2] - b[0], 1)
        hmax = max(a[3] - a[1], b[3] - b[1], 1)
        return (abs((a[0] + a[2]) / 2 - (b[0] + b[2]) / 2) < 0.35 * wmax
                and abs(a[3] - b[3]) < 0.25 * hmax and iou(a, b) > 0.0)

    @staticmethod
    def _comparable(a, b, max_ratio=3.0):
        """Boxes of similar size (area ratio <= max_ratio). Without this, a large remembered region
        (e.g. a floor region that merged a backpack, a stool and the floor between them) would
        swallow a DIFFERENT, smaller obstacle that later appears inside it (bug seen live 20:20:06)."""
        aa = max(1, (a[2] - a[0]) * (a[3] - a[1]))
        ab = max(1, (b[2] - b[0]) * (b[3] - b[1]))
        return max(aa, ab) / min(aa, ab) <= max_ratio

    @classmethod
    def _same_object(cls_, cls_a, box_a, cls_b, box_b, same_iou, cross_iou=0.5):
        """Same label: overlapping, or same base point with a comparable size. Two different YOLO labels:
        almost the same box (label flicker). Floor and YOLO classes are never 'the same' here."""
        v = iou(box_a, box_b)
        if cls_a == cls_b:
            return v >= same_iou or (cls_._base_close(box_a, box_b) and cls_._comparable(box_a, box_b))
        return cls_a < 80 and cls_b < 80 and v >= cross_iou

    def _kept(self, age, moved):
        """Still remembered: seen within memory_s, or the camera has stayed still since (see __init__)."""
        return age < self.memory_s or (moved <= self.turn_px and age < self.still_max_s)

    def _remembered(self, t, now):
        alive = {x.id for x in self.tracker.tracks if x.missed == 0}
        for m in self.memory:
            if m[3] != t.id and m[3] in alive:
                continue        # that remembered object is still being tracked: t is a DIFFERENT object
            if self._kept(now - m[2], m[4]) and self._same_object(m[0], m[1], t.cls, t.box, self.memory_iou):
                m[1], m[2], m[3], m[4] = t.box, now, t.id, 0.0    # same object reappearing in place
                return True
        return False

    @staticmethod
    def _shift(b, dx, dy):
        return (int(round(b[0] + dx)), int(round(b[1] + dy)), int(round(b[2] + dx)), int(round(b[3] + dy)))

    def _apply_camera_motion(self, dx, dy):
        """Move everything remembered with the image so a camera turn does not make a known obstacle
        look new. (dx, dy) = how far the picture content moved since the previous frame, in pixels."""
        step = abs(dx) + abs(dy)
        if step <= self.still_deadband_px:
            # v7.2: per-frame shifts this small are estimator noise. Applying them anyway made a
            # remembered door drift ~1500 px off-screen in 175 s with the camera resting (dev rec
            # 20261111-200430, 20:10:16-20:13:11; a monitor in view biased the estimate), so the door
            # was announced again. The tracker follows genuinely slow drift by box overlap.
            return
        moved = step
        for t in self.tracker.tracks:
            t.box = self._shift(t.box, dx, dy)
        for m in self.memory:
            m[1] = self._shift(m[1], dx, dy)
            m[4] += moved
        for k, (c, b) in list(self.alert_last.items()):
            self.alert_last[k] = (c, self._shift(b, dx, dy))
        for r in self.recent:
            r["box"] = self._shift(r["box"], dx, dy)
            r["motion"] += step
            r["moved"] += moved

    def _static_in_world(self, t):
        """True if an alerted object's detected box is where a STATIC object would be after the measured
        camera motion since it was last seen in the corridor (so any apparent movement is the camera)."""
        # v7.2: no "camera moved" precondition. v7.1 required motion > 0, which a resting camera always
        # had from estimator noise; with the v7.2 noise deadband a resting camera measures 0, and a wide
        # bed box touching the image edge (dev rec 20261111-201317, 20:22:07 -> 20:22:15) was treated
        # as "left the view" and announced again. An object whose box is still where it was (camera
        # still or compensated) has not left. A person walking out moves its box away -> still "left".
        for r in self.recent:
            if r["tid"] == t.id:
                return iou(r["box"], t.box) >= 0.3 or self._base_close(r["box"], t.box)
        return False

    @staticmethod
    def appearance(frame, box):
        """Colour signature of a box region (HSV hue/saturation histogram), or None if too small."""
        if frame is None:
            return None
        h, w = frame.shape[:2]
        x1, y1, x2, y2 = max(0, box[0]), max(0, box[1]), min(w, box[2]), min(h, box[3])
        if (x2 - x1) < 16 or (y2 - y1) < 16:
            return None
        hsv = cv2.cvtColor(frame[y1:y2:2, x1:x2:2], cv2.COLOR_BGR2HSV)
        hist = cv2.calcHist([hsv], [0, 1], None, [16, 8], [0, 180, 0, 256])
        return cv2.normalize(hist, hist).flatten()

    @staticmethod
    def _similar(h1, h2):
        if h1 is None or h2 is None:
            return None
        return float(cv2.compareHist(h1, h2, cv2.HISTCMP_CORREL))

    def _family(self, a, b):
        return (a >= 80) == (b >= 80)

    def _loose_match(self, r, t, min_sim):
        """Same obstacle seen again after the camera moved: same family (floor/YOLO), position within a
        tolerance that grows with the camera motion since it was last seen, and similar appearance."""
        if not self._family(r["cls"], t.cls) or not self._comparable(r["box"], t.box, self.reid_size_ratio):
            return False, None
        rc = ((r["box"][0] + r["box"][2]) / 2, r["box"][3])
        tc = ((t.box[0] + t.box[2]) / 2, t.box[3])
        size = max(r["box"][2] - r["box"][0], t.box[2] - t.box[0], 100)
        # Capped: an unlimited tolerance (it grew with accumulated camera motion) let a pillow be
        # "re-identified" as a stool 2000 px of turning later and never warned (dev rec 1, 20:06:15).
        # Missing a hazard is worse than repeating a warning, so re-identification stays conservative.
        tol = 0.5 * size + min(0.4 * r["motion"], self.reid_max_extra_px)
        # Vertical tolerance does NOT grow with camera motion: the measured vertical motion estimate
        # was accurate (-66 vs -69 px over a 24 s turn), only the horizontal one drifted. The pillow's
        # base was ~170 px below the stool's, so they must not be matched.
        hmax = max(r["box"][3] - r["box"][1], t.box[3] - t.box[1], 60)
        if abs(rc[0] - tc[0]) > tol or abs(rc[1] - tc[1]) > 0.6 * hmax + 40:
            return False, None
        sim = self._similar(r.get("hist"), self.appearance(self.frame, t.box))
        return (sim is not None and sim >= min_sim), sim

    def _reidentified(self, t, now):
        """An alerted obstacle that went out of tracking (camera turn, blur, lost track) and is seen
        again. Never matches an obstacle that is still being tracked (that would hide a new hazard)."""
        alive = {x.id for x in self.tracker.tracks if x.missed == 0}
        for r in reversed(self.recent):
            if r["ended"] or r["tid"] in alive or not self._kept(now - r["t_seen"], r["moved"]):
                continue
            ok, sim = self._loose_match(r, t, self.reid_sim)
            if ok:
                r.update(tid=t.id, box=t.box, t_seen=now, motion=0.0, moved=0.0)
                return f"#{r['tid']} looks the same (similarity {sim:.2f})"
        return None

    def _end(self, tid, reason, now):
        for r in self.recent:
            if r["tid"] == tid and r["ended"] is None:
                r["ended"], r["t_end"] = reason, now

    def repeat_reason(self, t, now):
        """Classify a new alert against alerts of the last `repeat_window` seconds (logging only)."""
        best = None
        for r in reversed(self.recent):
            if r["tid"] == t.id or now - r["t_alert"] > self.repeat_window:
                continue
            near = iou(r["box"], t.box) >= 0.2 or self._base_close(r["box"], t.box) \
                or self._loose_match(r, t, 0.5)[0]
            if near:
                best = r
                break
        if best is None:
            return "new", "no recent alert at this place"
        age = now - best["t_seen"]
        prev = f"previous #{best['tid']} {LABELS[best['cls']]} alerted {now - best['t_alert']:.1f} s ago"
        alive = any(x.id == best["tid"] and x.missed == 0 for x in self.tracker.tracks)
        if alive:
            return "new", f"different object next to a still-tracked one ({prev})"
        if best["ended"]:
            return "return", f"actual departure and return: {best['ended']} ({prev})"
        if best["cls"] != t.cls:
            if iou(best["box"], t.box) < 0.6:    # label flicker keeps nearly the same box
                return "new", (f"different label AND shape at a recently alerted place "
                               f"({LABELS[best['cls']]} -> {LABELS[t.cls]}; {prev})")
            return "repeat", f"changed label {LABELS[best['cls']]} -> {LABELS[t.cls]} ({prev}, lost {age:.1f} s)"
        if best["motion"] > self.turn_px:
            return "repeat", (f"camera turn: picture moved {best['motion']:.0f} px since it was last seen "
                              f"({prev}, lost {age:.1f} s)")
        return "repeat", f"lost track for {age:.1f} s without leaving ({prev})"

    def _alerted_under_other_source(self, t, now):
        """Only with --floor: a floor-segmentation candidate (class >= 80) and a YOLO detection (class < 80)
        covering the same place are the same object; announce it once, not under both names.
        Never applies between two YOLO classes, so YOLO-only behaviour is unchanged."""
        for m in self.memory:
            if (m[0] >= 80) == (t.cls >= 80) or not self._kept(now - m[2], m[4]):
                continue
            if iou(m[1], t.box) >= 0.3 or (
                    (contained(t.box, m[1]) >= 0.5 or contained(m[1], t.box) >= 0.5)
                    and self._comparable(m[1], t.box)):
                return True
        return False

    def _forget(self, tid, reason=None, now=None):
        self.memory = [m for m in self.memory if m[3] != tid]
        if reason:
            self._end(tid, reason, now)

    def update(self, dets, now, shift=(0.0, 0.0), frame=None):
        self.frame = frame
        self.decision = {}
        self._apply_camera_motion(*shift)
        before = {t.id: t for t in self.tracker.tracks}
        live = self.tracker.update(dets, shift)
        alive_ids = {t.id for t in self.tracker.tracks}
        # A track that vanished while touching the image edge is treated as having left the view.
        for tid, t in before.items():
            if tid not in alive_ids:
                x1, _, x2, _ = t.box
                if x1 <= self.edge * self.corridor.w or x2 >= (1 - self.edge) * self.corridor.w:
                    if t.alerted and self._static_in_world(t):
                        pass    # pushed out of view by a camera turn: keep remembering it
                    else:
                        self._forget(tid, "left the view at the image edge", now)
                self.out_since.pop(tid, None)
        for m in self.memory:
            if not self._kept(now - m[2], m[4]):
                self._end(m[3], f"not seen for {now - m[2]:.0f} s (camera moved {m[4]:.0f} px)", now)
        self.memory = [m for m in self.memory if self._kept(now - m[2], m[4])]
        self.recent = [r for r in self.recent if now - r["t_alert"] <= self.repeat_window
                       or self._kept(now - r["t_seen"], r["moved"])]
        active, active_boxes, status, candidates = set(), [], {}, []
        assessed = [(t, *self.corridor.assess(t.box, self.min_overlap, self.min_height,
                                               was_inside=bool(t.inside) and t.inside[-1]))
                    for t in live]
        in_boxes = [(t.id, t.box) for t, inside, _ in assessed if inside]
        for t, inside, reason in assessed:
            if inside:
                # A box lying mostly inside a larger in-corridor box (e.g. something held by a person)
                # is treated as part of that object, not as a separate obstacle.
                area = (t.box[2] - t.box[0]) * (t.box[3] - t.box[1])
                for oid, ob in in_boxes:
                    if oid != t.id and (ob[2] - ob[0]) * (ob[3] - ob[1]) > area \
                            and contained(t.box, ob) >= self.contain_th:
                        inside, reason = False, "inside a larger detection (held or part of it)"
                        break
            t.inside.append(inside)
            t.evidence.append((now, inside))
            status[t.id] = (inside, reason)
            if not inside:
                if t.alerted and self._static_in_world(t):
                    # Outside the corridor only because the CAMERA turned (the object is where the camera
                    # motion predicts a static object to be): not a departure, keep remembering it.
                    self.out_since.pop(t.id, None)
                    status[t.id] = (False, reason + "; camera turned, object did not move")
                    continue
                # Seen outside the corridor: if that lasts gone_s, the object has left -> a return is new.
                start = self.out_since.setdefault(t.id, now)
                if t.alerted and now - start >= self.gone_s:
                    t.alerted = False
                    self._forget(t.id, f"left the corridor for {self.gone_s:.0f} s", now)
                continue
            self.out_since.pop(t.id, None)
            t.last_in = now
            active.add(t.id)
            active_boxes.append((t.cls, t.box))
            if t.id in self.alert_last:
                self.alert_last[t.id] = (t.cls, t.box)
            if t.alerted:
                self.decision[t.id] = "already alerted"
                for m in self.memory:
                    if m[3] == t.id or self._same_object(m[0], m[1], t.cls, t.box, self.memory_iou):
                        m[1], m[2], m[3], m[4] = t.box, now, t.id, 0.0
                for r in self.recent:
                    if r["tid"] == t.id:
                        r["box"], r["t_seen"], r["motion"], r["moved"] = t.box, now, 0.0, 0.0
                        if self.frame is not None and t.hits % 5 == 0:
                            h = self.appearance(self.frame, t.box)
                            if h is not None:
                                r["hist"] = h
                continue
            n_ev = sum(1 for ts, i in t.evidence if i and now - ts <= self.persist_s)
            # v7.6c (2026-11-13 trace, 20:20:09 'oven'): the evidence rule confirmed a FAR, weak (conf 0.40-0.54)
            # object at the corridor's far end that kept drifting beside it - a warning v7.5 never gave. It now
            # applies only when the object's base is in the NEAR part of the image (lower 1 - evidence_near_frac,
            # the floor model's own near line). Far objects keep the v7.5 rule exactly.
            if t.box[3] < self.evidence_near_frac * self.corridor.h:
                n_ev = 0
            if sum(t.inside) < self.need and n_ev < self.need:
                # v7.6: confirmed EITHER by the v7.5 rule (6 of the last 8 frames) OR by 6 in-path detections within
                # persist_s - missed frames (detection gaps) no longer count against a real object
                self.suppressed["not yet persistent"] += 1
                self.decision[t.id] = (f"not yet persistent ({sum(t.inside)}/{self.need} frames, "
                                       f"{n_ev}/{self.need} detections in {self.persist_s:.1f} s)")
                continue
            if now - t.last_alert < self.realert_s:
                self.suppressed["re-alert cooldown"] += 1
                self.decision[t.id] = "re-alert cooldown"
                continue
            mem_before = [(m[3], LABELS[m[0]]) for m in self.memory]
            if self._remembered(t, now):
                t.alerted = True
                self.suppressed["same stationary object already alerted"] += 1
                self.decision[t.id] = f"SUPPRESSED: matched remembered object (memory {mem_before})"
                self.suppress_log.append((now, t.id, LABELS[t.cls], self.decision[t.id]))
                continue
            if self._alerted_under_other_source(t, now):
                t.alerted = True
                self.suppressed["same object already alerted by floor/label"] += 1
                self.decision[t.id] = "SUPPRESSED: same place as an alert from the other source (floor/YOLO)"
                self.suppress_log.append((now, t.id, LABELS[t.cls], self.decision[t.id]))
                continue
            reid = self._reidentified(t, now)
            if reid:
                t.alerted = True
                self.suppressed["same obstacle seen again after camera motion"] += 1
                self.reid_log.append((now, t.id, reid))
                self.decision[t.id] = f"SUPPRESSED: re-identified {reid}"
                self.suppress_log.append((now, t.id, LABELS[t.cls], self.decision[t.id]))
                continue
            if getattr(self, "_retry", {}).get(t.id, 0.0) > now:      # v9.2 D1: several undelivered attempts -> back off
                self.decision[t.id] = "waiting after undelivered warnings"
                continue
            self.decision[t.id] = "candidate"
            candidates.append(t)
        # Same-class object seen outside the corridor for gone_s while a remembered one has not been seen
        # inside since then: assume it moved out (tracker may have given it a new ID) and forget it.
        for t in live:
            start = self.out_since.get(t.id)
            if start is not None and now - start >= self.gone_s:
                for m in self.memory:
                    if m[0] == t.cls and m[2] < start:
                        self._end(m[3], f"a {LABELS[t.cls]} was seen leaving the corridor", now)
                self.memory = [m for m in self.memory if not (m[0] == t.cls and m[2] < start)]
        self.active_ids, self.active_boxes, self.status = active, active_boxes, status
        if len(self.alert_last) > 50:
            self.alert_last = dict(list(self.alert_last.items())[-20:])
        if candidates and now - self.last_alert < self.min_gap:
            for c in candidates:
                self.decision[c.id] = f"waiting for the {self.min_gap:.0f} s gap after the previous warning"
        if not candidates or now - self.last_alert < self.min_gap:
            return None
        # Prefer the object covering most of the corridor width at its base, then the lowest base.
        # This is an ordering heuristic only, not a distance estimate.
        def coverage(c):
            left, right = self.corridor.span_at(c.box[3])
            return max(0.0, min(c.box[2], right) - max(c.box[0], left)) / max(1.0, right - left)
        t = max(candidates, key=lambda c: (coverage(c), c.box[3]))
        if self.prio_hook is not None:       # v7.8 DEV: proposal is logged; live it never changes t
            prop = self.prio_hook(candidates, t, coverage, now)
            if self.prio_apply and prop is not None:
                t = prop
        self.last_repeat = self.repeat_reason(t, now)
        self._attempt = getattr(self, "_attempt", 0) + 1     # v9.4 C: every alert is one numbered delivery attempt
        undo = {"t": t, "t_last": t.last_alert, "f_last": self.last_alert, "al": self.alert_last.get(t.id), "now": now,
                "attempt": self._attempt}
        t.alerted = True
        t.last_alert = now
        self.memory.append([t.cls, t.box, now, t.id, 0.0])
        self.recent.append({"tid": t.id, "cls": t.cls, "box": t.box, "t_alert": now, "t_seen": now,
                            "ended": None, "t_end": None, "motion": 0.0, "moved": 0.0,
                            "hist": self.appearance(self.frame, t.box)})
        self.alert_last[t.id] = (t.cls, t.box)
        self.last_alert = now
        undo["mem"], undo["rec"] = self.memory[-1], self.recent[-1]      # v9.2 D1: what to take back if not delivered
        self._deliv = getattr(self, "_deliv", {})
        self._deliv[t.id] = undo
        for k in list(self._deliv)[:-50]:
            del self._deliv[k]
        return t

    # ---- v9.2 D1: an alert is not a delivered warning -------------------------------------------------------
    def attempt_of(self, tid):
        """v9.4 C: the number of the current delivery attempt for track `tid` (None if none is open)."""
        return getattr(self, "_deliv", {}).get(tid, {}).get("attempt")

    def delivery(self, tid, status, now, min_s=1.0, attempt=None, voice_off=False):
        """Speech report for the alert of track `tid`. -> 'started' | 'delivered' | 'unspoken' | 'undone' | None.
        v9.4 C: a report naming another attempt than the open one is ignored (None)."""
        u = getattr(self, "_deliv", {}).get(tid)
        if u is None or (attempt is not None and u.get("attempt") != attempt):
            return None
        if status == "started":
            u["started"] = now
            return "started"
        # v9.3 R2: completed, or cut BY the Speaker after the protected part ("cut:<played>:<needed>"). A failed
        # player ("failed:...") or a cut without its protected part is not delivered, whatever the elapsed time.
        part = status.split(":")
        cut_ok = (part[0] == "cut" and len(part) >= 3 and float(part[2]) > 0 and float(part[1]) >= float(part[2]))
        if status == "completed" or cut_ok:
            self._deliv.pop(tid, None)
            getattr(self, "unspoken", set()).discard(tid)
            return "delivered"
        if status in ("dropped:muted", "dropped:disabled"):
            self.unspoken = getattr(self, "unspoken", set())
            self.unspoken.add(tid)                       # nothing was heard; re-evaluated when the voice returns
            return "unspoken"
        return self.undo_alert(tid, now, status, voice_off=voice_off or self.voice_off_report(status))

    @staticmethod
    def voice_off_report(status):
        """v9.9 R: was this alert withdrawn because the voice was switched off? Answered from the reason the Speaker
        put into the report when it ended the playback or cleared the queue ("cut:<played>:<needed>:mute",
        "dropped:cleared:mute") - never from the speaker's state when the report is read. A report without a reason
        (older format) is not exempt."""
        p = str(status).split(":")
        if p[0] == "cut":
            return len(p) >= 4 and p[3] in ("mute", "disabled")
        if p[0] == "dropped":
            return len(p) >= 3 and p[1] == "cleared" and p[2] in ("mute", "disabled")
        return False

    def undo_alert(self, tid, now, why, voice_off=False):
        u = getattr(self, "_deliv", {}).pop(tid, None)
        if u is None:
            return None
        t = u["t"]
        t.alerted, t.last_alert = False, u["t_last"]
        if self.last_alert == u["now"]:
            self.last_alert = u["f_last"]
        self.memory = [m for m in self.memory if m is not u["mem"]]
        self.recent = [r for r in self.recent if r is not u["rec"]]
        if u["al"] is None:
            self.alert_last.pop(tid, None)
        else:
            self.alert_last[tid] = u["al"]
        self._undeliv, self._retry = getattr(self, "_undeliv", {}), getattr(self, "_retry", {})
        if voice_off:
            # v9.8 M: withdrawn because the voice was off (mute), not because playback failed: no count, no wait
            self._retry[tid] = now
        else:
            self._undeliv[tid] = self._undeliv.get(tid, 0) + 1      # (Track has __slots__: kept here, by track id)
            self._retry[tid] = now + (10.0 if self._undeliv[tid] >= 3 else 0.0)
        self.undelivered = getattr(self, "undelivered", 0) + 1
        return "undone"

    def overdue(self, now, max_s=15.0):
        """v9.3 R1: alerts whose speech has reported nothing final for max_s (stuck player / lost report)."""
        un = getattr(self, "unspoken", set())
        return [tid for tid, u in getattr(self, "_deliv", {}).items()
                if tid not in un and now - u.get("started", u["now"]) > max_s]

    def reevaluate_unspoken(self, now):
        """The voice is back: alerts given while it was off are undone for objects STILL in the path (they are then
        alerted through the normal rules, one at a time); for objects that have gone nothing is said."""
        undone = []
        for tid in list(getattr(self, "unspoken", set())):
            if self.is_active(tid):
                if self.undo_alert(tid, now, "unspoken while the voice was off", voice_off=True):     # v9.8 M
                    undone.append(tid)
            else:
                getattr(self, "_deliv", {}).pop(tid, None)
        self.unspoken = set()
        return undone                                    # v9.3 R3: the ids, so the hazard layer can be told

    def is_active(self, tid):
        """True while the alerted object is still in the corridor, tolerating tracker ID switches:
        any in-corridor track of the same class overlapping its last known box counts."""
        if tid in self.active_ids:
            return True
        last = self.alert_last.get(tid)
        if last is None:
            return False
        cls, box = last
        return any(self._same_object(c, b, cls, box, 0.3) for c, b in self.active_boxes)


# --- Voice output ---
VERSION_LABEL = ("SafeStep v9.15 DEV (v9.14 + sensor timers follow delivery, steady-motion matching, queue wait counts all warnings; v9.13 + Buddy link restored in the launcher; started sensor/filter warnings finish, unspoken alerts cover nothing, fragments of a warned identity, steady route-edge rule, urgency from the same identity only; steadier floor plane while the camera is still; in-path hysteresis in the hazard layer, no urgent from unspoken decisions, sensor and water-probe speech; a player that already exited keeps its own result when mute follows; the reason a playback was ended travels with its report; hazards decided while muted are re-evaluated at unmute also from the revival cache; a playing obstacle warning is finished before an equal-priority one; cut reported by who ended the playback, started hazard warnings play to the end; hazard-layer attempt numbers, region coverage tied to its delivery; entry points, bounded fallback, cache revocation; delivery fixes R1-R3; audit fixes F1-F7; announced-area suppression OFF; new-layer speech OFF unless --hazard-speak) - NOT VALIDATED: "
                 "do not rely on it for walking")


# --- demo mode (owner 26 Nov 2026): --demo-mode, OFF unless the option is given ---------------------------------
# ON: fault / degraded messages go to the LOG only (never spoken, never drawn). Obstacle, sensor-distance and water
# warnings are NOT touched. OFF: every line below takes the old branch.
DEMO_MODE = False
DEMO_LABEL = "SafeStep v9.17 prototype"


def startup_text(failed, demo=False):
    """What is said at the start: the list of failed parts, or 'SafeStep ready.' (always in demo mode)."""
    return "SafeStep ready." if (demo or not failed) else voice_text_startup(failed)


def demo_object_facts(t, frame_w, track_dist, scale=1.0):
    """Demo mode, for Buddy's scene answer: where the object is across the picture (cx 0..1) and its distance
    reading IF one exists (the camera depth estimate, 0-5 m as for --speak-distance). No reading -> no key:
    a number is never made up."""
    out = {"cx": round((t.box[0] + t.box[2]) / 2.0 / max(1, frame_w), 3)}
    z = (track_dist.get(t.id) or (None,))[0]
    try:
        m = float(z) * float(scale)
    except (TypeError, ValueError):
        return out
    if 0.0 < m <= 5.0:
        out["dist_m"] = round(m, 2)
    return out


def demo_enrich(objects, tracks, frame_w, track_dist):
    """Demo mode: add demo_object_facts to the state objects that buddy_link.build_state made from the same tracks
    (same order: every track that is not missed). Counts differ -> nothing is added (never the wrong object)."""
    live = [t for t in tracks if not t.missed]
    if len(live) != len(objects):
        return objects
    for o, t in zip(objects, live):
        try:
            o.update(demo_object_facts(t, frame_w, track_dist))
        except Exception:  # noqa: BLE001
            pass
    return objects


def voice_text_startup(failed):
    return "SafeStep started with problems: " + "; ".join(failed) + "."


def voice_text_unmute(names):
    return "Voice on. SafeStep is not fully working: " + "; ".join(sorted(names)) + "."


def write_json_atomic(path, obj):
    """Small state files in /dev/shm for the supervisor and the buddy. Never raises."""
    if not path:
        return
    try:
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump(obj, f)
        os.replace(tmp, path)
    except OSError:
        pass


class AudioKeepAlive:
    """v7.5: keeps the audio output stream open between phrases with a very quiet noise floor.

    Why: PulseAudio's module-suspend-on-idle closes the Bluetooth stream ~5 s after the last phrase, and WILLEN
    drops the start of the next phrase (2026-11-12 checks C/D: phrases were sent complete, the start was still
    lost; digital silence before the phrase did not help on 2026-11-12 23:26). A continuous, non-zero stream keeps
    both the PulseAudio sink and the speaker's amplifier awake. Level default -66 dBFS (about 16 of 32767).
    Costs Bluetooth bandwidth and speaker battery. If pacat dies it is restarted; failure only means the old
    behaviour (no keep-alive), never a blocked warning."""

    def __init__(self, level_dbfs=-66.0, rate=16000, cmd=None, log=print, wanted=None):
        # wanted(): only while the voice is ON (owner is sound-sensitive: nothing at all plays while muted)
        self.wanted = wanted or (lambda: True)
        self.amp = max(1, int(round(32767 * 10 ** (level_dbfs / 20.0))))
        self.rate, self.log = rate, log
        self.cmd = cmd or ["pacat", "--playback", "--raw", "--format=s16le", f"--rate={rate}", "--channels=1",
                           "--latency-msec=300", "--client-name=safestep-keepalive",
                           "--stream-name=keep-alive"]
        self.proc, self.running, self.restarts = None, True, 0
        rng = np.random.default_rng(1)
        self.block = (rng.integers(-self.amp, self.amp + 1, size=rate // 10)).astype(np.int16).tobytes()  # 100 ms
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        backoff = 1.0
        while self.running:
            if not self.wanted():
                time.sleep(0.2)
                continue
            try:
                self.proc = subprocess.Popen(self.cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL)
                self.log(f"{ts()} audio keep-alive: on ({20 * np.log10(self.amp / 32767):.0f} dBFS noise floor)")
                t_start = time.monotonic()
                next_t = time.monotonic()
                while self.running and self.proc.poll() is None:
                    if not self.wanted():           # muted: close the stream, play nothing
                        self.proc.terminate()
                        self.proc.wait(timeout=2)
                        self.log(f"{ts()} audio keep-alive: off (voice muted)")
                        break
                    self.proc.stdin.write(self.block)
                    self.proc.stdin.flush()
                    next_t += 0.1
                    time.sleep(max(0.0, next_t - time.monotonic()))
                if time.monotonic() - t_start > 30:
                    backoff = 1.0
            except (OSError, ValueError, BrokenPipeError):
                pass
            if not self.running:
                break
            if not self.wanted():
                continue
            self.restarts += 1
            self.log(f"{ts()} audio keep-alive: stream ended; restarting in {backoff:.0f} s")
            time.sleep(backoff)
            backoff = min(backoff * 2, 30.0)

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def close(self):
        self.running = False
        try:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
        except OSError:
            pass

# buddy chat < status < ordinary warning (obstacle, degraded part) < urgent (very close, camera failure)
PRIO_CHAT, PRIO_STATUS, PRIO_WARNING, PRIO_URGENT = 0, 1, 2, 3

# v7.2: an ordinary obstacle warning is protected for its whole phrase. "Obstacle ahead" lasts
# 0.93-1.16 s (measured / synthesised at the default rate); 1.3 s leaves margin for a Bluetooth stream.
OBSTACLE_PROTECT_S = 1.3


class Speaker:
    """Speaks short messages on a background thread so capture and inference never wait.

    Each message has a priority, a validity check and an optional protection time (protect_s).
    - Dropped before speaking if older than max_age or no longer valid.
    - A message of HIGHER priority interrupts at once: urgent (very close, camera failure) over
      everything; warnings over status and buddy chat.
    - A message of EQUAL priority (warning vs warning) interrupts at once, unless the current message
      is still inside its protection time; then it waits only for the rest of that protection.
      Only a protected (obstacle) message interrupts at equal priority; others queue as in v7.1.
      Only ordinary obstacle warnings are protected (protect_s=1.3 s, the whole "Obstacle ahead"), so
      e.g. an obstacle warning interrupts a long "distance sensors not working" message immediately.
    - While speaking, a message no longer valid for 0.6 s is cut short, but never inside its protection.
    - Optional interrupt_gap_s of silence after a cut (default 0 = OFF). Tried at 0.25 s on 2026-11-12:
      it did NOT stop the clipped start of "Camera disconnected" on WILLEN, and that phrase was clipped
      even when played alone from silence (step C), so the clipping is not caused by interruption.
      Kept switchable for later experiments; off because it only added delay.
    - Optional urgent_lead_in (e.g. "Warning,"): spoken before URGENT messages only, so that if WILLEN /
      the Bluetooth stream drops the start of a new utterance, the loss falls on the lead-in and not on
      "camera ..." / "very close ...". The class default is "" (off); the demo passes "Warning," by default
      since step D on 2026-11-12 (owner heard "camera disconnected" in full; it was clipped without it).
      It lengthens urgent messages by about 0.4-0.5 s; ordinary warnings are unchanged.
    """

    def __init__(self, voice, volume, rate, max_age, enabled=True, cmd_for=None, capacity=3,
                 interrupt_gap_s=0.0, urgent_lead_in="", quiet_preroll_ms=0, speaking_file=None):
        self.urgent_lead_in = urgent_lead_in.strip()
        # v7.5: start/end of every utterance, so the buddy's microphone ignores SafeStep's own speech
        self.speaking_file = speaking_file
        self.on_unmute = None                        # v7.5: called after unmuting (main: confirm voice + problems)
        self.wav_for = None                          # v7.5: text -> pre-rendered WAV path or None (voice_cache)
        self.current_item = None
        self.wav_wait_s, self.wav_peek = 0.0, None   # v7.5: status messages may wait this long for Buddy's voice
        # v7.4: leading silence for BUDDY speech only (PRIO_CHAT / PRIO_STATUS), so the Bluetooth stream that
        # PulseAudio suspends after 5 s idle is running before the first word. Warnings never get it (no delay).
        self.quiet_preroll_ms = int(quiet_preroll_ms)
        self.voice, self.volume, self.rate, self.max_age = voice, volume, rate, max_age
        self.current_start, self.current_protect = 0.0, 0.0
        self.cut_why = None                          # v9.9 R: why the CURRENT playback was ended by the Speaker
        self.cut_proc = None                         # v9.10 X: the player PROCESS that a cancel actually signalled
        self.interrupt_gap_s, self.last_cut_t = interrupt_gap_s, -1e9
        self.cmd_for = cmd_for or (lambda text: ["spd-say", "-w", "-o", "espeak-ng", "-y", self.voice,
                                                 "-i", str(self.volume), "-r", str(self.rate), text])
        self.enabled = enabled and (cmd_for is not None or shutil.which("spd-say") is not None)
        if enabled and not self.enabled:
            print("voice disabled: spd-say not found", flush=True)
        self.muted = False
        self.items, self.capacity = [], capacity     # (priority, t_enqueued, seq, text, still_valid, protect_s)
        self.cv = threading.Condition()
        self.seq = 0
        self.results = {}                            # v9.2 F5: seq -> callback(status) for delivery reports
        # v9.3: use_files None = play voice FILES only with the real voice (as before); file_cmd = the file player
        self.use_files, self.file_cmd = None, (lambda path: ["paplay", path])
        self.cancels = 0                             # v9.3 R2: playbacks cancelled BY the Speaker (intentional)
        self.launch_failures = self.player_failures = 0
        self._wav_checked, self._cur_seq = {}, None
        # v9.3 R1: a player that never exits must not block the worker (limits far above any real phrase length)
        self.max_warn_play_s, self.max_play_s = 12.0, 60.0
        self.proc = None
        self.current_prio = None
        self.lock = threading.Lock()
        self.spoken = self.dropped_stale = self.dropped_invalid = self.cut_short = self.dropped_full = 0
        self.interrupted = self.replaced = 0
        self.last_text = ""
        self.last_warning = None                     # (text, monotonic time) of the last warning spoken
        self.log = []                                # (event, text) for tests
        self.running = True
        self.thread = threading.Thread(target=self._run, daemon=True)
        if self.enabled:
            self.thread.start()

    def say(self, text, still_valid=lambda: True, priority=PRIO_WARNING, protect_s=0.0, max_age=None,
            audio_file=None, on_result=None):
        """max_age (v7.4): per-message staleness limit; None = the global one (warnings keep 1.5 s).
        Buddy replies use a longer one so they can wait behind a warning instead of being lost."""
        if priority >= PRIO_WARNING:                  # v7.4: remembered when RAISED (also while muted)
            self.last_warning = (text, time.monotonic())
        if not self.enabled or self.muted:
            self._notify(on_result, "dropped:" + ("muted" if self.muted else "disabled"))    # v9.2 F5
            return
        if getattr(self, "warnings_off", False) and priority == PRIO_STATUS and audio_file is None \
                and "not fully working" in text:
            self._notify(on_result, "dropped:muted")     # Buddy test mode: the 60 s reminder stays in the log only
            return
        if (getattr(self, "buddy_resume", False) and priority == PRIO_WARNING
                and time.monotonic() - getattr(self, "warn_said", {}).get(text, -1e9) < 20.0):
            # v9.17 (owner 25 Nov 22:00): Buddy's answer must not wait behind REPEATED warnings. The same words
            # were spoken less than 20 s ago and Buddy is answering: not said again now (urgent ones always are).
            cur = getattr(self, "current_item", None)
            busy = (self.current_prio is not None and self.current_prio <= PRIO_STATUS and cur is not None
                    and cur[7] is not None) or any(it[0] <= PRIO_STATUS and it[7] is not None for it in self.items)
            if busy:
                self.log.append(("repeat_skipped", text))
                print(f"{ts()} repeated warning not spoken while Buddy answers (said {time.monotonic() - self.warn_said[text]:.0f} s ago): {text}",
                      flush=True)
                self._notify(on_result, "dropped:muted")
                return
        if priority >= PRIO_WARNING and getattr(self, "warnings_off", False):
            self._notify(on_result, "dropped:muted")     # Buddy test mode (owner 25 Nov): warnings logged, not spoken
            return
        buddys = priority == PRIO_CHAT or (priority == PRIO_STATUS and audio_file is not None)
        if buddys and ((self.current_prio is not None and self.current_prio >= PRIO_WARNING)
                       or any(it[0] >= PRIO_WARNING for it in self.items)):
            if not getattr(self, "buddy_resume", False):
                self.log.append(("buddy_dropped", text))
                print(f"{ts()} Buddy message dropped (a warning is playing or queued): {text[:60]}", flush=True)
                return
            # v9.17 --buddy-resume (owner 25 Nov): the answer waits behind the warning instead of being lost
            max_age = max(max_age or 0.0, 45.0)
            self.log.append(("buddy_waits", text))
            print(f"{ts()} Buddy message waits behind a warning", flush=True)
        with self.cv:
            if priority >= PRIO_WARNING:
                # v7.4c (owner 2026-11-13): a warning ends the chat. Queued buddy chat is dropped, so an
                # interrupted answer never resumes by itself after the warning ("repeat" replays it on request).
                n0 = len(self.items)
                self.items = [it for it in self.items if getattr(self, "buddy_resume", False)
                              or not (it[0] == PRIO_CHAT or (it[0] == PRIO_STATUS and it[7] is not None))]
                if len(self.items) < n0:
                    self.log.append(("chat_dropped", text))
                    print(f"{ts()} queued Buddy messages dropped ({n0 - len(self.items)}) because of a warning", flush=True)
            self.seq += 1
            self.items.append((priority, time.monotonic(), self.seq, text, still_valid, protect_s, max_age,
                               audio_file if priority <= PRIO_STATUS else None))   # pre-rendered audio: buddy only
            if on_result is not None:
                self.results[self.seq] = on_result
            if len(self.items) > self.capacity:     # drop the lowest-priority, then oldest, message
                victim = min(self.items, key=lambda it: (it[0], it[2]))
                self.items.remove(victim)
                self.dropped_full += 1
                self._result(victim[2], "dropped:overflow")
            self.cv.notify()
        cur = self.current_prio
        if cur is None:
            return
        played = time.monotonic() - self.current_start
        # equal priority: an obstacle warning (protected) interrupts only a message that is NOT an obstacle warning
        # (no protected part). v9.7 Q1 (owner 2026-11-15): a playing obstacle warning is FINISHED first; the new one
        # waits in the queue. Other equal-priority messages queue behind it as in v7.1.
        if priority > cur or (priority == cur and protect_s > 0 and not (self.current_protect or 0.0) > 0.0):
            self.interrupted += 1
            self.log.append(("interrupt", text))
            print(f"{ts()} speech interrupted after {played:.2f} s by "
                  f"{'a higher-priority' if priority > cur else 'an equal-priority'} message: {text}", flush=True)
            item = self.current_item
            self._cancel_current("interrupt")        # v9.9 R
            # v7.5 (owner check 12:53: "SafeStep ready." was cut by a warning and never heard): SafeStep's OWN status
            # messages (not Buddy: those carry an audio file) are said again after the warning. Chat never resumes.
            resumed = getattr(self, "resumed_at", {})
            self.resumed_at = {k: v for k, v in resumed.items() if time.monotonic() - v < 30.0}
            if (item is not None and item[0] == PRIO_STATUS and item[7] is None and priority > PRIO_STATUS
                    and item[3] not in self.resumed_at and all(it[3] != item[3] for it in self.items)):
                self.resumed_at[item[3]] = time.monotonic()      # v9.1 S2: at most once per 30 s, no duplicates
                with self.cv:
                    self.seq += 1
                    # it waits behind the warning(s): allow 10 s, not the warnings' 1.5 s staleness limit
                    self.items.append((item[0], time.monotonic(), self.seq) + tuple(item[3:6])
                                      + (max(item[6] or 0.0, 10.0), item[7]))
                    self.cv.notify()
                self.log.append(("resume", item[3]))
                print(f"{ts()} will repeat after the warning: {item[3]}", flush=True)
            # v9.17 --buddy-resume (owner 25 Nov): a Buddy answer cut by a warning is said again, from its start,
            # after the warning (at most twice per answer)
            br = getattr(self, "buddy_resumes", {})
            if (getattr(self, "buddy_resume", False) and item is not None and item[0] <= PRIO_STATUS
                    and item[7] is not None and priority >= PRIO_WARNING and br.get(item[3], 0) < 2
                    and all(it[3] != item[3] for it in self.items)):
                br[item[3]] = br.get(item[3], 0) + 1
                self.buddy_resumes = dict(list(br.items())[-20:])
                with self.cv:
                    self.seq += 1
                    self.items.append((item[0], time.monotonic(), self.seq) + tuple(item[3:6]) + (45.0, item[7]))
                    self.cv.notify()
                self.log.append(("buddy_resume", item[3]))
                print(f"{ts()} Buddy's answer will be said again after the warning", flush=True)

    # v9.2 F5: delivery reports. status: "dropped:<why>" (never played), "started", "completed",
    # "cut:<seconds played>". The callback runs on the speech thread: it must only hand the status over.
    @staticmethod
    def _notify(cb, status):
        if cb is not None:
            try:
                cb(status)
            except Exception as e:  # noqa: BLE001 - a report must never break the voice
                print(f"{ts()} speech result callback failed: {e}", flush=True)

    def _result(self, seq_id, status, final=True):
        cb = self.results.pop(seq_id, None) if final else self.results.get(seq_id)
        self._notify(cb, status)

    LEAD_IN_S = 0.7                                  # v9.3 R2: time taken by the spoken "Warning," lead-in

    def _wav_ok(self, path):
        """v9.3 R2: a cached voice file must BE audio (readable WAV with frames), not merely exist."""
        try:
            st = os.stat(path)
            key = (st.st_mtime_ns, st.st_size)
            if self._wav_checked.get(path) == key:
                return True
            with wave.open(path, "rb") as w:
                ok = w.getnframes() > 0 and w.getframerate() > 0 and w.getnchannels() in (1, 2)
            if ok:
                self._wav_checked[path] = key
            return ok
        except Exception:  # noqa: BLE001
            return False

    @staticmethod
    def _launch(cmd):
        """v9.3 R1: start a player; -> (process or None, error text). Never raises."""
        try:
            return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL), None
        except Exception as e:  # noqa: BLE001
            return None, f"{type(e).__name__}: {e}"

    def _watch(self, text, priority, still_valid, protect_s, protect_eff, t_start, cancels0):
        """v9.4 P: ONE playback routine, used for the primary player and for the old-voice fallback.
        Bounded: a player still running at the limit is stopped and reported failed. Interruptible: mute, an obstacle
        that has gone, a waiting warning after the protected part. Leaves no player running.
        -> "completed" | "cut:<played>:<needed>:<why>" (ended BY the Speaker; v9.9: with the reason) | "failed:<why>"."""
        proc = self.proc
        invalid_since, stuck, seen_off = None, False, None
        while proc.poll() is None:
            if self.muted or not self.running:
                seen_off = "mute" if self.muted else "shutdown"     # v9.9 R: what THIS thread saw when it stopped
                break
            played = time.monotonic() - t_start
            if played > (self.max_warn_play_s if priority >= PRIO_WARNING else self.max_play_s):
                stuck = True
                break
            if not still_valid():
                invalid_since = invalid_since or time.monotonic()
                if (time.monotonic() - invalid_since > 0.6 and played >= protect_eff
                        and not getattr(still_valid, "finish_once_started", False)):       # v9.6 K
                    self._cancel_current("invalid")
                    self.cut_short += 1
                    self.last_text = f"{text} (cut short)"
                    self.log.append(("cut", text))
                    print(f"{ts()} speech cut short after {played:.2f} s (no longer valid): {text}", flush=True)
                    break
            else:
                invalid_since = None
            if not protect_s and priority <= PRIO_WARNING:
                # v9.13 C3: what is playing is NOT an obstacle warning (status, degraded part, Buddy). An obstacle
                # warning that is waiting takes over at once. say() does this when the warning arrives, but misses it
                # when it arrives in the instant this message is being started (2026-11-22: waited 3.97 s, expired).
                with self.cv:
                    waiting = [it for it in self.items if it[0] >= PRIO_WARNING and it[0] >= priority and it[5] > 0
                               and time.monotonic() - it[1] <= self.max_age and it[4]()]
                if waiting:
                    self._cancel_current("replaced")
                    self.replaced += 1
                    self.log.append(("replaced", text))
                    print(f"{ts()} speech ended after {played:.2f} s for a waiting obstacle warning: {text}", flush=True)
                    break
            if protect_s and played >= protect_eff:
                # protection over: a HIGHER-priority warning that is waiting takes over. v9.7 Q2: an equal-priority
                # one no longer does - the sentence that is playing is finished first.
                with self.cv:
                    waiting = [it for it in self.items if it[0] > priority and it[5] > 0
                               and time.monotonic() - it[1] <= self.max_age and it[4]()]
                if waiting:
                    self._cancel_current("replaced")
                    self.replaced += 1
                    self.log.append(("replaced", text))
                    print(f"{ts()} speech ended after its protected {played:.2f} s for a waiting warning: "
                          f"{text}", flush=True)
                    break
            time.sleep(0.05)
        played = time.monotonic() - t_start
        rc = proc.poll()
        # v9.10 X: "ours" only if a cancel signalled THIS process while it was running, or if this thread now has to
        # stop a player that is still running (voice off / shutting down). Not: a counter that moved for another
        # playback, and not the mute state at this later moment.
        signalled = self.cut_proc is proc
        ended_by_us = signalled or (rc is None and not stuck)
        if proc.poll() is None:                           # never leave a player behind
            try:
                proc.terminate()
                proc.wait(timeout=0.5)
            except Exception:  # noqa: BLE001
                try:
                    proc.kill()
                    proc.wait(timeout=0.5)
                except Exception:  # noqa: BLE001
                    pass
        if stuck:
            self.player_failures += 1
            self.log.append(("player_stuck", text))
            print(f"{ts()} SPEECH FAILED: player still running after {played:.1f} s for \"{text}\": stopped", flush=True)
            return f"failed:stuck:{played:.2f}"
        # v9.6 S: WHO ended it decides, not the exit code. The real file player (paplay) exits 0 when it is stopped,
        # so a stopped clip used to be reported "completed" (2026-11-15 live: cut at 1.41 s of 2.28 s = "completed").
        if ended_by_us or rc is None:
            # v9.9 R: the reason recorded when the playback was ended (a cancel call, or what this thread saw);
            # "stop" if neither is known. It is never worked out later from the speaker's state.
            return f"cut:{played:.2f}:{protect_eff:.2f}:{(self.cut_why if signalled else None) or seen_off or 'stop'}"
        if rc == 0:
            return "completed"
        self.player_failures += 1
        self.log.append(("player_failed", text))
        print(f"{ts()} SPEECH FAILED: player exited with status {rc} after {played:.2f} s for \"{text}\"", flush=True)
        return f"failed:exit{rc}:{played:.2f}"

    def build_cmd(self, text, priority):
        cmd = self.cmd_for(text)
        if (self.quiet_preroll_ms > 0 and priority <= PRIO_STATUS and cmd and cmd[0] == "spd-say"
                and cmd[-1] == text):
            esc = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            # espeak-ng drops a break at the very start; after an empty <mark/> it keeps it (checked offline:
            # 500 ms -> first sound at 511 ms)
            ssml = f'<speak><mark name="p"/><break time="{self.quiet_preroll_ms}ms"/>{esc}</speak>'
            cmd = cmd[:-1] + ["-x", ssml]
        return cmd

    def _take(self):
        with self.cv:
            if not self.items:
                self.cv.wait(timeout=0.2)
            if not self.items:
                return None
            best = max(self.items, key=lambda it: (it[0], -it[2]))   # highest priority, then oldest
            self.items.remove(best)
            return best

    def _clear(self, why="stop"):
        with self.cv:
            gone = [it[2] for it in self.items]
            self.items.clear()
        for seq_id in gone:
            self._result(seq_id, "dropped:cleared:" + why)      # v9.9 R: why the queue was cleared

    def _cancel_current(self, why="stop"):
        self.cancels += 1                            # (kept as a counter; no longer used to classify an end)
        self.last_cut_t = time.monotonic()
        with self.lock:
            if self.proc and self.proc.poll() is None:
                # v9.10 X: recorded only when a player that is STILL RUNNING is signalled, and for that process.
                # A player that has already exited was not ended by this call: nothing is recorded for it, so a
                # later mute cannot turn its own result (completed / failed) into a cut. First reason wins.
                if self.cut_proc is not self.proc:
                    self.cut_proc, self.cut_why = self.proc, why
                self.proc.terminate()
        if self.cmd_for and self.cmd_for("x")[0] == "spd-say":
            subprocess.run(["spd-say", "-C"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def stop(self, why="stop"):
        self._clear(why)
        self._cancel_current(why)

    def stop_chat(self):
        """v7.4: stop buddy chat only (queued and playing); warnings and status are untouched."""
        with self.cv:
            self.items = [it for it in self.items if it[0] != PRIO_CHAT]
        if self.current_prio == PRIO_CHAT:
            self.log.append(("chat_stopped", ""))
            self._cancel_current("stop_chat")

    def toggle_mute(self):
        self.muted = not self.muted
        if self.muted:
            self.stop("mute")                        # v9.9 R
        print(f"{ts()} voice {'MUTED' if self.muted else 'ON'}", flush=True)
        if not self.muted and self.on_unmute:
            try:
                self.on_unmute()
            except Exception as e:                   # never let a callback break the voice
                print(f"{ts()} unmute callback failed: {e}", flush=True)

    def _run(self):
        """v9.3 R1: the speech worker survives an error in one item; that item is reported as failed."""
        while self.running:
            try:
                self._run_items()
            except Exception as e:  # noqa: BLE001
                print(f"{ts()} SPEECH WORKER ERROR ({type(e).__name__}: {e}): item reported failed, worker continues",
                      flush=True)
                self.log.append(("worker_error", repr(e)))
                self._result(self._cur_seq, "failed:worker-error")
                self.current_prio = None
                time.sleep(0.05)

    def _run_items(self):
        while self.running:
            item = self._take()
            if item is None:
                continue
            priority, t_enq, seq_id, text, still_valid, protect_s, item_max_age, audio_file = item
            self._cur_seq = seq_id
            age = time.monotonic() - t_enq
            if self.muted:
                self._result(seq_id, "dropped:muted")
                continue
            # v9.7 Q3: time spent waiting behind a PLAYING warning is not staleness (at most 4 s of allowance); the
            # validity check below still drops a warning whose obstruction has gone
            # v9.15 Q: ALL the time the voice was occupied by something of warning priority or above while this
            # warning waited (v9.7 counted only the most recently finished warning, so a third valid warning expired)
            _now = time.monotonic()
            waited = (sum(max(0.0, min(_e, _now) - max(_s, t_enq)) for _s, _e in getattr(self, "warn_busy_log", []))
                      if (priority >= PRIO_WARNING and protect_s > 0) else 0.0)         # obstacle warnings only
            if age - min(waited, 8.0) > (item_max_age if item_max_age is not None else self.max_age):
                self.dropped_stale += 1
                self.log.append(("stale", text))
                print(f"{ts()} speech dropped (stale {age:.2f}s): {text}", flush=True)
                self._result(seq_id, "dropped:stale")
                continue
            if not still_valid():
                self.dropped_invalid += 1
                self.last_text = f"{text} (dropped)"
                self.log.append(("invalid", text))
                print(f"{ts()} speech dropped (no longer valid before speaking): {text}", flush=True)
                self._result(seq_id, "dropped:invalid")
                continue
            gap = self.interrupt_gap_s - (time.monotonic() - self.last_cut_t)
            if gap > 0:
                time.sleep(gap)            # short silence after a cut so the new phrase's start is heard
            spoken = (f"{self.urgent_lead_in} {text}" if self.urgent_lead_in and priority >= PRIO_URGENT
                      else text)
            if spoken != text:
                self.log.append(("lead_in", spoken))
            if not audio_file and self.wav_for is not None:
                audio_file = self.wav_for(spoken)       # v7.5: pre-rendered Piper phrase, or None -> espeak at once
                if (audio_file is None and self.wav_wait_s > 0 and not protect_s and priority < PRIO_WARNING):   # v9.2 V1: warnings never wait
                    # a STATUS-type message that is new may wait up to wav_wait_s for Buddy's voice - but never
                    # while anything more important is waiting (obstacle and urgent warnings never wait)
                    deadline, higher = time.monotonic() + self.wav_wait_s, False
                    while audio_file is None and time.monotonic() < deadline and self.running and not self.muted:
                        with self.cv:
                            higher = any(it[0] > priority for it in self.items)
                        if higher:
                            break
                        time.sleep(0.05)
                        audio_file = (self.wav_peek or self.wav_for)(spoken)
                    if higher:                          # put it back behind the more important message
                        with self.cv:
                            self.seq += 1
                            if seq_id in self.results:              # the report follows the re-queued message
                                self.results[self.seq] = self.results.pop(seq_id)
                            self.items.append((priority, time.monotonic(), self.seq, text, still_valid, protect_s,
                                               max(item_max_age or 0.0, 10.0), None))
                        self.log.append(("deferred", text))
                        continue
            if audio_file and os.path.exists(audio_file) and not self._wav_ok(audio_file):    # v9.3 R2
                print(f"{ts()} voice file for \"{spoken}\" is not valid audio ({audio_file}): not used", flush=True)
                self.log.append(("invalid_audio", text))
                audio_file = None
            old_voice = False
            if self.wav_for is not None and not (audio_file and os.path.isfile(audio_file)):
                fb, higher = None, False
                if priority >= PRIO_WARNING:
                    # v9.2 V1: a warning is never discarded and never waits for want of a voice file
                    for cand in ([text] if spoken != text else []) + (["Obstacle ahead. Please pause."] if protect_s else []):
                        fb = (self.wav_peek or self.wav_for)(cand)
                        if fb and not self._wav_ok(fb):         # a substitute must be valid audio (v9.3 R2)
                            fb = None
                        if fb:
                            print(f"{ts()} no Buddy-voice audio for \"{spoken}\": Buddy-voice substitute \"{cand}\" played", flush=True)
                            break
                    if fb is None:
                        old_voice = True
                        self.old_voice_used = getattr(self, "old_voice_used", 0) + 1
                        self.log.append(("old_voice", text))
                        print(f"{ts()} FALLBACK: no Buddy-voice audio for \"{spoken}\" - spoken at once in the OLD voice "
                              f"(emergency fallback #{self.old_voice_used})", flush=True)
                deadline = time.monotonic() + 6.0
                while fb is None and not old_voice and time.monotonic() < deadline and self.running and not self.muted:
                    with self.cv:
                        higher = any(it[0] > priority for it in self.items)
                    if higher:
                        break
                    fb = (self.wav_peek or self.wav_for)(spoken)
                    if fb is None:
                        time.sleep(0.05)
                if higher:
                    with self.cv:
                        self.seq += 1
                        if seq_id in self.results:                  # the report follows the re-queued message
                            self.results[self.seq] = self.results.pop(seq_id)
                        self.items.append((priority, time.monotonic(), self.seq, text, still_valid, protect_s,
                                           max(item_max_age or 0.0, 10.0), None))
                    self.log.append(("deferred", text))
                    continue
                if priority >= PRIO_WARNING and not old_voice and (fb is None or not os.path.isfile(fb)):
                    old_voice = True                         # a warning is never dropped for want of a file
                    self.old_voice_used = getattr(self, "old_voice_used", 0) + 1
                    self.log.append(("old_voice", text))
                    print(f"{ts()} FALLBACK: voice file for \"{spoken}\" unusable - spoken in the OLD voice", flush=True)
                if not old_voice and (fb is None or not os.path.isfile(fb)):
                    self.log.append(("no_buddy_audio", text))
                    self._result(seq_id, "dropped:no_audio")
                    print(f"{ts()} NOT SPOKEN (no Buddy-voice audio after 6 s; the old voice is disabled): {text}", flush=True)
                    continue
                audio_file = None if old_voice else fb
            use_files = self.use_files if self.use_files is not None else (self.cmd_for("x")[0] == "spd-say")
            from_file = bool(audio_file and os.path.isfile(audio_file) and use_files)
            # v9.3 R2: the protected part includes the spoken lead-in, so a replacement cannot cut "Warning, ..." early
            protect_eff = protect_s + (self.LEAD_IN_S if protect_s and spoken != text else 0.0)
            cancels0 = self.cancels
            self.cut_why = None                      # v9.9 R: no reason yet for the playback that starts now
            with self.lock:
                proc, err = self._launch(self.file_cmd(audio_file) if from_file else self.build_cmd(spoken, priority))
                if proc is None and from_file and priority >= PRIO_WARNING:
                    # v9.3 R1: the FILE player cannot start; a warning goes to the old voice at once
                    print(f"{ts()} FALLBACK: file player could not start ({err}); \"{spoken}\" in the OLD voice", flush=True)
                    self.log.append(("old_voice", text))
                    self.old_voice_used = getattr(self, "old_voice_used", 0) + 1
                    from_file = False
                    proc, err = self._launch(self.build_cmd(spoken, priority))
                if proc is not None:
                    self.proc = proc
                    self.current_start, self.current_protect = time.monotonic(), protect_eff
                    self.current_prio = priority
                    self.current_item = item
            if proc is None:                                 # v9.3 R1: reported, worker alive, next item can play
                self.launch_failures += 1
                self.log.append(("launch_failed", text))
                print(f"{ts()} SPEECH FAILED: player could not be started for \"{text}\" ({err})", flush=True)
                self._result(seq_id, "failed:launch")
                continue
            write_json_atomic(self.speaking_file, {"speaking": True, "t_mono": self.current_start,
                                                   "prio": priority,       # v9.17: Buddy removes a warning's echo
                                                   "text": spoken})
            t_start = self.current_start
            print(f"{ts()} SAY \"{text}\" (priority {priority}, queued {age * 1000:.0f} ms"
                  f"{f', protected {protect_s:.1f} s' if protect_s else ''})", flush=True)
            self.log.append(("say", text))
            if priority >= PRIO_WARNING:
                ws_ = getattr(self, "warn_said", {})
                ws_[text] = time.monotonic()
                self.warn_said = dict(list(ws_.items())[-30:])
            self._result(seq_id, "started", final=False)
            self.last_text = text
            self.spoken += 1
            status = self._watch(text, priority, still_valid, protect_s, protect_eff, t_start, cancels0)
            if (status.startswith("failed:exit") and from_file and priority >= PRIO_WARNING and self.running
                    and not self.muted):
                # the voice FILE could not be played: the warning is said in the old voice, once, and that playback
                # runs under exactly the same rules as the first (v9.4 P: it used to have its own unbounded loop)
                proc2, err2 = self._launch(self.build_cmd(spoken, priority))
                if proc2 is None:
                    status = "failed:launch"
                else:
                    print(f"{ts()} FALLBACK: \"{spoken}\" repeated in the OLD voice after the file player failed", flush=True)
                    self.log.append(("old_voice", text))
                    self.old_voice_used = getattr(self, "old_voice_used", 0) + 1
                    cancels0 = self.cancels
                    self.cut_why = None              # v9.9 R (the fallback playback is a new playback)
                    with self.lock:
                        self.proc = proc2
                        self.current_start, self.current_protect = time.monotonic(), protect_eff
                        self.current_prio = priority
                    status = self._watch(text, priority, still_valid, protect_s, protect_eff, self.current_start, cancels0)
            if priority >= PRIO_WARNING:
                self.warn_busy = (t_start, time.monotonic())     # v9.7 Q3: when a warning occupied the voice
                self.warn_busy_log = (getattr(self, "warn_busy_log", []) + [self.warn_busy])[-8:]      # v9.15 Q
            self._result(seq_id, status)
            self.current_prio = None
            write_json_atomic(self.speaking_file, {"speaking": False, "t_mono": time.monotonic(), "prio": priority,
                                                   "text": spoken})

    def close(self):
        self.running = False
        if self.enabled:
            self.stop("shutdown")                    # v9.9 R


def color_for(c):
    rng = np.random.default_rng(c * 7919)
    return tuple(int(v) for v in rng.integers(64, 255, 3))


def draw(frame, dets, flt, fps, infer_ms, total_ms, speaker):
    overlay = frame.copy()
    cv2.fillPoly(overlay, [flt.corridor.poly], (0, 140, 255))
    cv2.addWeighted(overlay, 0.18, frame, 0.82, 0, frame)
    cv2.polylines(frame, [flt.corridor.poly], True, (0, 140, 255), 2)
    cv2.putText(frame, "walking corridor" if DEMO_MODE else "walking corridor (image region, not a verified path)",
                (int(flt.corridor.poly[3][0]), int(flt.corridor.poly[3][1]) - 8),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 140, 255), 1)
    for x1, y1, x2, y2, c, cf in dets:
        col = color_for(c)
        cv2.rectangle(frame, (x1, y1), (x2, y2), col, 2)
        label = f"{LABELS[c]} {cf:.2f}"
        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)
        ty = max(th + 6, y1)
        cv2.rectangle(frame, (x1, ty - th - 6), (x1 + tw + 6, ty), col, -1)
        cv2.putText(frame, label, (x1 + 3, ty - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 2)
    for t in flt.tracker.tracks:
        if t.missed or t.id not in flt.status:
            continue
        inside, _ = flt.status[t.id]
        if inside:
            x1, y1, x2, y2 = t.box
            cv2.rectangle(frame, (x1 - 3, y1 - 3), (x2 + 3, y2 + 3), (0, 0, 255), 3)
            tag = f"#{t.id} in corridor {sum(t.inside)}/{flt.window}" + (" ALERTED" if t.alerted else "")
            cv2.putText(frame, tag, (x1, min(frame.shape[0] - 30, y2 + 20)), cv2.FONT_HERSHEY_SIMPLEX,
                        0.55, (0, 0, 255), 2)
    hud = f"End-to-end FPS: {fps:5.1f} | inference {infer_ms:4.1f} ms | loop {total_ms:4.1f} ms | objects: {len(dets)}"
    cv2.rectangle(frame, (0, 0), (frame.shape[1], 62), (0, 0, 0), -1)
    cv2.putText(frame, hud, (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 255, 0), 2)
    if not speaker.enabled:
        vstate, vcol = "VOICE: OFF", (160, 160, 160)
    elif speaker.muted:
        vstate, vcol = "VOICE: MUTED", (0, 165, 255)
    else:
        vstate, vcol = "VOICE: ON", (0, 255, 255)
    vline = (f"{vstate} | last: \"{speaker.last_text}\" | spoken {speaker.spoken} | dropped stale "
             f"{speaker.dropped_stale}, left corridor {speaker.dropped_invalid}, cut short {speaker.cut_short}")
    if DEMO_MODE:
        vline = f"{vstate} | last: \"{speaker.last_text}\""
    cv2.putText(frame, vline, (10, 52), cv2.FONT_HERSHEY_SIMPLEX, 0.55, vcol, 2)
    if not DEMO_MODE:
        cv2.putText(frame, "PRELIMINARY image-based alert filter: no distance, no clear-path claims. m mute, s stop, q quit",
                    (10, frame.shape[0] - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)


def main():
    global DEMO_MODE
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="/home/athisayacherub/safestep/models/yolo11n_fp16.engine")
    ap.add_argument("--device", default="/dev/video0")
    ap.add_argument("--conf", type=float, default=0.40)
    ap.add_argument("--iou", type=float, default=0.45)
    ap.add_argument("--fullscreen", action="store_true")
    ap.add_argument("--no-voice", action="store_true", help="detection only, no speech")
    ap.add_argument("--start-muted", action="store_true")
    ap.add_argument("--voice", default="English (America)+f3")
    ap.add_argument("--volume", type=int, default=-40, help="spd-say volume, -100..100")
    ap.add_argument("--rate", type=int, default=-10, help="spd-say rate, -100..100")
    ap.add_argument("--stale", type=float, default=1.5, help="drop queued speech older than this (s)")
    ap.add_argument("--urgent-lead-in", default="Warning,",
                    help="word spoken before URGENT messages only, so a clipped start of a Bluetooth utterance "
                         "falls on it; '' = off. Default 'Warning,' since the 2026-11-12 step D listen on WILLEN "
                         "('camera disconnected' heard in full; one listen only)")
    ap.add_argument("--corridor", default="0.30,0.70,0.42,0.58,0.45",
                    help="bottom-left,bottom-right,top-left,top-right x fractions, top-edge y fraction")
    ap.add_argument("--persist", default="6/8", help="frames in corridor / window before an alert")
    ap.add_argument("--min-overlap", type=float, default=0.25,
                    help="fraction of corridor width a box base must cover")
    ap.add_argument("--min-height", type=float, default=0.08, help="ignore boxes shorter than this fraction")
    ap.add_argument("--persist-s", type=float, default=1.5,
                    help="v7.6: also confirm an obstacle after `need` in-path detections within this many seconds")
    ap.add_argument("--snapshots", default="",
                    help="v9.2: OFF by default. Folder for alert snapshots and latest.jpg; images are saved only "
                         "when a folder is given")
    ap.add_argument("--label-config", default="/home/athisayacherub/safestep/config/label_naming.json",
                    help="JSON: default_conf, agreement, per_class {name: min mean confidence}")
    ap.add_argument("--label-conf", type=float, default=None,
                    help="override default_conf from the config (0 = name whenever the label agrees)")
    ap.add_argument("--no-motion", action="store_true",
                    help="disable camera-motion compensation (v5 behaviour)")
    ap.add_argument("--record", action="store_true",
                    help="save raw frames + timestamps to recordings/<time>/ for offline replay")
    ap.add_argument("--record-lossless", action="store_true", help="v7.6b DEV: with --record, save PNG (lossless)")
    ap.add_argument("--decision-log", action="store_true",
                    help="v7.6b DEV: with --record, per-frame JSON log of every track, its decision, revivals, warnings")
    ap.add_argument("--label-log", action="store_true",
                    help="log every tracked object's label and confidence each frame to logs/labels_*.jsonl")
    ap.add_argument("--floor", action="store_true",
                    help="add floor-segmentation obstacle candidates (off by default)")
    ap.add_argument("--seg-engine",
                    default="/home/athisayacherub/safestep/models/segformer_b0_ade_floor_512x288_fp16.engine")
    ap.add_argument("--seg-every", type=int, default=2, help="run floor segmentation every N frames")
    ap.add_argument("--floor-near", type=float, default=0.6,
                    help="floor candidates need their base below this fraction of image height")
    ap.add_argument("--sensors", action="store_true",
                    help="read the ESP32 distance sensors via esp32/sensor_feed.py (state file below)")
    ap.add_argument("--sensor-state", default="/dev/shm/safestep_sensors.json")
    ap.add_argument("--sensor-voice", action="store_true",
                    help="also SPEAK fresh sensor readings closer than 30 cm (off by default; the ESP32 "
                         "buzzer already alerts on its own). Never combined with camera warnings.")
    ap.add_argument("--audio-prefer", default=None,
                    help="substring of the intended audio output (e.g. 'bluez' or 'usb'); warn if not active")
    ap.add_argument("--degraded-reminder", type=float, default=60.0,
                    help="seconds between spoken reminders while SafeStep is degraded")
    ap.add_argument("--buddy", action="store_true",
                    help="v7.4 DEV: link to the buddy process (state file + speech socket + t/r/i/d keys)")
    ap.add_argument("--voice-engine", choices=("piper", "espeak"), default="piper",
                    help="v7.5: Piper (Buddy's voice, pre-rendered, espeak until a phrase is ready) or espeak only")
    ap.add_argument("--no-keepalive", action="store_true",
                    help="v7.5: do NOT keep the audio stream open between phrases (old behaviour)")
    ap.add_argument("--keepalive-level", type=float, default=-66.0, help="keep-alive noise level, dBFS")
    ap.add_argument("--sink-volume", type=int, default=None,
                    help="v7.5: output volume %% to set at start-up and after every speaker reconnection")
    ap.add_argument("--bt-device", default=None,
                    help="v7.5: MAC of the paired Bluetooth speaker to reconnect when it drops (with --audio-prefer)")
    ap.add_argument("--heartbeat-file", default="/dev/shm/safestep_heartbeat.json",
                    help="v7.5: written every second for the supervisor ('' = off)")
    ap.add_argument("--depth", action="store_true",
                    help="v7.7 DEV: camera depth ESTIMATES per obstacle (display + log only; never spoken)")
    ap.add_argument("--depth-engine",
                    default="/home/athisayacherub/safestep/models/depth/da2_metric_indoor_s_518x294_fp16.engine")
    ap.add_argument("--depth-hz", type=float, default=5.0, help="at most this many depth maps per second")
    ap.add_argument("--depth-max-age", type=float, default=0.6,
                    help="older depth (capture time) is not used: distance unknown")
    ap.add_argument("--depth-log", action="store_true", help="per-object depth estimates to logs/depth_*.jsonl")
    ap.add_argument("--prio-shadow", action="store_true",
                    help="v7.8 DEV: log the depth-based order next to the existing one (never changes warnings)")
    ap.add_argument("--prio-band", type=float, default=0.15, help="tentative relative band (not a proven margin)")
    ap.add_argument("--no-location-wording", dest="location_wording", action="store_false",
                    help="v9.1: say plain 'Obstacle ahead' instead of '<what> ahead / on your left / right. Please pause.'")
    ap.add_argument("--speak-distance", action="store_true",
                    help="v9.16.2: add 'about N metres' (camera depth ESTIMATE, rounded to 0.5 m, 0.5-5 m) to "
                         "camera obstacle warnings. OFF by default. NOT VALIDATED. Needs --depth")
    ap.add_argument("--distance-scale", type=float, default=1.0,
                    help="v9.16.2: the depth estimate is multiplied by this before it is spoken (one-point calibration)")
    ap.add_argument("--buddy-resume", action="store_true",
                    help="v9.17 (owner 25 Nov), OFF by default: a Buddy answer waits behind a warning and is said "
                         "again after a warning cut it, instead of being dropped")
    ap.add_argument("--demo-mode", action="store_true",
                    help="owner 26 Nov: fault / degraded messages go to the log only (not spoken, not drawn); the "
                         "start says 'SafeStep ready.'. Obstacle warnings unchanged. OFF by default")
    ap.add_argument("--guide", action="store_true",
                    help="v9.17: end camera obstacle warnings with 'Move left.' / 'Move right.' when the floor model "
                         "shows that side open (image rule, see route_guidance.lane_report); otherwise 'Please "
                         "pause.' as before. OFF by default. NOT VALIDATED. Needs --floor")
    ap.add_argument("--hazard-speak", action="store_true",
                    help="v9.0 RC: SPEAK hazard-layer decisions (generic 'Obstacle ahead', warning priority). OFF by "
                         "default until an announced listening check; without it decisions are logged/shown only")
    ap.add_argument("--hazard-shadow", action="store_true",
                    help="v8.0 DEV: ongoing-hazard layer over proposals + filter tracks; logs WOULD-say decisions to "
                         "logs/hazard_*.jsonl and shows them on screen; never speaks. Needs --proposals")
    ap.add_argument("--proposals", action="store_true",
                    help="v7.9 DEV: class-independent obstacle proposals from depth + floor geometry; overlay and "
                         "logs/proposals_*.jsonl ONLY (never spoken, never a candidate). Needs --depth and --floor")
    ap.add_argument("--speaking-file", default="/dev/shm/safestep_speaking.json",
                    help="v7.5: start/end of each utterance, for the buddy's microphone ('' = off)")
    args = ap.parse_args()
    DEMO_MODE = bool(args.demo_mode)
    if DEMO_MODE:
        print(f"{ts()} DEMO MODE ON: fault and degraded messages are written to THIS LOG only (not spoken, not "
              f"shown on the screen). Obstacle, sensor and water warnings are spoken as usual.", flush=True)

    startup = []                                     # (component, ok, detail)
    speaker = Speaker(args.voice, args.volume, args.rate, args.stale, enabled=not args.no_voice,
                      urgent_lead_in=args.urgent_lead_in, quiet_preroll_ms=0,   # silent pre-roll did not help
                      speaking_file=args.speaking_file or None)
    # on WILLEN (2026-11-12 23:26 check); buddy speech gets an audible "Buddy," lead-in in buddy_link instead
    speaker.muted = args.start_muted
    speaker.buddy_resume = bool(args.buddy_resume)
    # Buddy test mode (owner 25 Nov): SAFESTEP_QUIET_WARNINGS=1 -> warnings are decided and logged but NOT spoken.
    # Only for testing Buddy at a desk. Never for walking. Off unless the variable is set (demo.sh buddytest).
    speaker.warnings_off = os.environ.get("SAFESTEP_QUIET_WARNINGS") == "1"
    if speaker.warnings_off:
        print(f"{ts()} WARNING SPEECH OFF (Buddy test mode): obstacle, sensor and water warnings are NOT spoken. "
              f"Not for walking.", flush=True)
    vcache = None
    if speaker.enabled and args.voice_engine == "piper":
        try:
            import voice_cache
            vcache = voice_cache.VoiceCache(voice_cache.phrases(COCO[:80], args.urgent_lead_in.strip()),
                                            log=lambda m: print(f"{ts()} {m}", flush=True))
            speaker.wav_for, speaker.wav_peek, speaker.wav_wait_s = vcache.get, vcache.peek, 1.5
            if args.speak_distance:                                   # v9.16.2: OFF by default
                for _p in distance_phrases():
                    vcache.request(_p)
                print(f"{ts()} SPEAK DISTANCE ON (estimate x {args.distance_scale:g}, NOT VALIDATED): "
                      f"{sum(1 for _p in distance_phrases() if voice_cache.cached(_p))} of "
                      f"{len(distance_phrases())} distance phrases ready; a phrase that is not ready is "
                      f"spoken without its distance", flush=True)
            if args.guide:                                            # v9.17: OFF by default
                _gp = guide_phrases(COCO[:80], args.speak_distance)
                for _p in _gp:
                    vcache.request(_p)
                print(f"{ts()} GUIDE ON (move left / right from the floor picture, NOT VALIDATED): "
                      f"{sum(1 for _p in _gp if voice_cache.cached(_p))} of {len(_gp)} guidance phrases ready; "
                      f"a phrase that is not ready is spoken with 'Please pause.'", flush=True)
            n_ready = sum(1 for p in voice_cache.phrases(COCO[:80], args.urgent_lead_in.strip()) if voice_cache.cached(p))
            print(f"{ts()} voice: Piper for SafeStep phrases ({n_ready} ready; others in espeak until rendered)",
                  flush=True)
        except Exception as e:                       # never let the nicer voice stop the warnings
            print(f"{ts()} Piper voice unavailable ({e.__class__.__name__}); espeak voice used", flush=True)
    keepalive = None                                 # created AFTER the mute state is set (12:41: 6 ms on while muted)
    if speaker.enabled and not args.no_keepalive and shutil.which("pacat"):
        keepalive = AudioKeepAlive(args.keepalive_level, log=lambda m: print(m, flush=True),
                                   wanted=lambda: not speaker.muted)
    startup.append(("voice", speaker.enabled, "on" if speaker.enabled and not speaker.muted
                    else ("muted" if speaker.enabled else "spd-say not found")))
    link = None
    if args.buddy:
        try:
            import buddy_link
            link = buddy_link.BuddyLink(log=lambda m: print(f"{ts()} {m}", flush=True))
            print(f"{ts()} buddy link: listening on {link.say_path}; keys t=talk r=repeat i=status d=describe",
                  flush=True)
        except Exception as e:                      # the buddy is optional: never block obstacle processing
            link = None
            print(f"{ts()} buddy link FAILED ({e.__class__.__name__}: {e}); running without the buddy", flush=True)
    det = TRTDetector(args.engine)
    print(f"{ts()} engine loaded: input {det.host[det.inp].shape} output {det.host[det.out].shape}", flush=True)
    startup.append(("object detector", True, os.path.basename(args.engine)))
    need, window = (int(v) for v in args.persist.split("/"))

    pipeline = (f"v4l2src device={args.device} ! image/jpeg,width=1280,height=720,framerate=30/1 ! "
                "nvv4l2decoder mjpeg=1 ! nvvidconv ! video/x-raw,format=BGRx ! videoconvert ! "
                "video/x-raw,format=BGR ! appsink drop=true max-buffers=1 sync=false")
    # Camera at startup: do not exit silently. Say so and keep retrying until it works or we are stopped.
    stop = {"flag": False}
    signal.signal(signal.SIGINT, lambda *a: (print(f"{ts()} QUIT: SIGINT received", flush=True), stop.update(flag=True)))
    signal.signal(signal.SIGTERM, lambda *a: (print(f"{ts()} QUIT: SIGTERM received", flush=True), stop.update(flag=True)))
    warned_cam, frame = False, None
    while not stop["flag"]:
        cap = cv2.VideoCapture(pipeline, cv2.CAP_GSTREAMER)
        ok, frame = cap.read() if cap.isOpened() else (False, None)
        if ok:
            break
        cap.release()
        write_json_atomic(args.heartbeat_file, {"t_mono": time.monotonic(), "pid": os.getpid(), "frames": 0,
                                                "starting": True, "camera_problems": ["lost"],
                                                "voice": "muted" if speaker.muted else "on"})
        if not warned_cam:
            print(f"{ts()} STARTUP FAIL: camera not available ({args.device}); retrying every 2 s", flush=True)
            if DEMO_MODE:
                print(f"{ts()} DEMO MODE: NOT spoken (log only): Camera not available. SafeStep cannot see.", flush=True)
            else:
                speaker.say("Camera not available. SafeStep cannot see.", priority=PRIO_URGENT)
            warned_cam = True
        time.sleep(2.0)
    if frame is None:
        sys.exit("stopped before the camera became available")
    startup.append(("camera", True, f"{frame.shape[1]}x{frame.shape[0]}" + (" (after retrying)" if warned_cam else "")))
    corridor = Corridor(args.corridor, frame.shape[1], frame.shape[0])
    flt = ObstacleFilter(corridor, need=need, window=window, min_overlap=args.min_overlap,
                         min_height=args.min_height, persist_s=args.persist_s)
    global LABEL_HISTORY
    naming = {"default_conf": 0.6, "agreement": 0.7, "per_class": {}, "history": LABEL_HISTORY,
              "min_frames": 0, "name_classes": list(COMMON_CLASSES)}
    if args.label_config and os.path.exists(args.label_config):
        with open(args.label_config) as f:
            naming.update({k: v for k, v in json.load(f).items() if not k.startswith("_")})
    if args.label_conf is not None:
        naming["default_conf"] = args.label_conf
    naming["per_class"] = {k: float(v) for k, v in naming["per_class"].items() if not k.startswith("_")}
    LABEL_HISTORY = int(naming["history"])
    if naming.get("name_classes") in ("all", None):          # "all" in the settings file: no class list
        naming["name_classes"] = None
    print(f"{ts()} naming classes (name_classes): {naming['name_classes'] or 'ALL'}; an obstruction without its own "
          f"label takes the detector's label of the same place under the same rule", flush=True)
    print(f"naming: name spoken only with >= {naming['min_frames']} frames of evidence, label agreeing in "
          f">= {naming['agreement']:.0%} of the last {LABEL_HISTORY} frames, and mean confidence >= "
          f"{naming['default_conf']} (per-class: {naming['per_class'] or 'none'}); otherwise '{GENERIC}'",
          flush=True)
    label_log = None
    if args.label_log:
        os.makedirs(os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs"), exist_ok=True)
        label_log = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs",
                                      time.strftime("labels_%Y%m%d-%H%M%S.jsonl")), "w", buffering=1)
        print(f"label log: {label_log.name}", flush=True)
    motion = None if args.no_motion else MotionEstimator(frame.shape[1], frame.shape[0])
    cam_px = 0.0
    recorder = None
    dec_log, dec_rev = None, [0]
    if args.record:
        recorder = FrameRecorder(os.path.join(os.path.dirname(os.path.abspath(__file__)), "recordings",
                                              time.strftime("%Y%m%d-%H%M%S")), lossless=args.record_lossless)
        print(f"recording frames to {recorder.folder} ({'PNG lossless' if args.record_lossless else 'JPEG'})",
              flush=True)
        if args.decision_log:
            dec_log = open(os.path.join(recorder.folder, "decisions.jsonl"), "w", buffering=1)
            print(f"decision log: {dec_log.name}", flush=True)
    print(f"camera-motion compensation: {'off' if motion is None else 'on'}", flush=True)
    fs = None
    floor_cands, floor_info = [], []
    if args.floor:
        try:
            sys.path.insert(0, os.path.join(os.path.expanduser("~"), "safestep", "floor"))   # shared floor module
            sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "floor"))
            import floor_obstacles as fo
            fs = fo.FloorSeg(TRTDetector, args.seg_engine, every=args.seg_every)
            fs.update(frame)
            region = fo.corridor_region(corridor.poly, frame.shape[1], frame.shape[0], *fs.lab.shape)
            print(f"{ts()} floor: on (engine {os.path.basename(args.seg_engine)}, every {args.seg_every} frames, "
                  f"near {args.floor_near})", flush=True)
            startup.append(("floor model", True, "on"))
        except (Exception, SystemExit) as e:          # keep running without it, but say so
            fs = None
            startup.append(("floor model", False, f"failed to load ({e.__class__.__name__}): "
                                                 "obstacles without a detector class will NOT be warned"))
    depth, dist, dlog = None, None, None
    if args.depth:
        import depth_est
        depth = depth_est.DepthWorker(lambda: TRTDetector(args.depth_engine), hz=args.depth_hz,
                                      log=lambda m: print(f"{ts()} {m}", flush=True))
        dist = depth_est.DistanceTracker(max_age_s=args.depth_max_age)
        print(f"{ts()} depth: loading {os.path.basename(args.depth_engine)} in the background (estimates are "
              f"shown and logged only; warnings never wait for depth)", flush=True)
        if args.depth_log:
            os.makedirs(os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs"), exist_ok=True)
            dlog = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs",
                                     time.strftime("depth_%Y%m%d-%H%M%S.jsonl")), "w", buffering=1)
            print(f"depth log: {dlog.name}", flush=True)
    prio = None
    if depth is not None and args.prio_shadow:
        import prio_shadow
        prio = prio_shadow.PrioShadow(depth, frame.shape[1], frame.shape[0], log_path=os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "logs", time.strftime("prio_%Y%m%d-%H%M%S.jsonl")),
            band=args.prio_band)
        flt.prio_hook = prio.choose
        print(f"{ts()} prio shadow: logging the depth-based order to {prio.log.name} (warnings unchanged)", flush=True)
    propw = None
    hz, hz_flash = None, (0.0, "")
    if args.proposals:
        if depth is None or fs is None:
            print(f"{ts()} proposals: OFF (need --depth and --floor)", flush=True)
        else:
            try:
                import obstacle_proposals
                propw = obstacle_proposals.ProposalWorker(
                    frame.shape[1], frame.shape[0], corridor.poly, depth_est.floor_mask_for,
                    log_path=os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs",
                                          time.strftime("proposals_%Y%m%d-%H%M%S.jsonl")),
                    log=lambda m: print(f"{ts()} {m}", flush=True), process=True)
                propw.last_seq = -1
                if args.hazard_shadow:
                    import hazard_layer
                    hz = hazard_layer.HazardShadow(frame.shape[1], frame.shape[0], log_path=os.path.join(
                        os.path.dirname(os.path.abspath(__file__)), "logs",
                        time.strftime("hazard_%Y%m%d-%H%M%S.jsonl")),
                        idlog_path=os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", time.strftime("identity_%Y%m%d-%H%M%S.jsonl")),
                        corridor=corridor, min_overlap=args.min_overlap, min_height_frac=args.min_height)
                    hz.appearance_fn = ObstacleFilter.appearance     # appearance revival after camera turns
                    print(f"{ts()} hazard shadow: on, logs {hz.log.name} (never spoken; no 'path clear')", flush=True)
                print(f"{ts()} proposals: on, own thread, overlay + {propw.logf.name} only (never spoken)", flush=True)
            except Exception as e:  # noqa: BLE001
                propw = None
                print(f"{ts()} proposals: failed to start ({e.__class__.__name__}: {e}); warnings unaffected",
                      flush=True)
    sensors = SensorMonitor(args.sensor_state) if args.sensors else None
    if sensors is not None:
        deadline = time.monotonic() + 3.0             # give the feed a moment after connecting
        while time.monotonic() < deadline and sensors.update(time.monotonic())["link"] != "ok":
            time.sleep(0.25)
            sensors.last_read = -1e9
        startup.append(("distance sensors", sensors.link == "ok",
                        "ok" if sensors.link == "ok" else f"{sensors.link}: {sensors.link_why}"))
    audio = AudioWatch(prefer=args.audio_prefer, bt_device=args.bt_device, volume_pct=args.sink_volume)
    sink, aok, awhy = audio.check()
    audio.sink, audio.ok, audio.why = sink, aok, awhy
    startup.append(("audio output", aok, sink if aok else awhy))
    failed = [(c, d) for c, ok_, d in startup if not ok_ and c != "voice"]
    for c, ok_, d in startup:
        print(f"{ts()} STARTUP {'OK  ' if ok_ else 'FAIL'} {c}: {d}", flush=True)
    if failed and not DEMO_MODE:
        speaker.say(voice_text_startup([c for c, _ in failed]), priority=PRIO_WARNING)
    else:
        if failed:
            print(f"{ts()} DEMO MODE: NOT spoken (log only): {voice_text_startup([c for c, _ in failed])}", flush=True)
        speaker.say(startup_text([c for c, _ in failed], DEMO_MODE), priority=PRIO_STATUS)
    permanent_problems = [f"{c}: {d}" for c, d in failed if c == "floor model"]
    print(f"{ts()} VERSION {VERSION_LABEL}", flush=True)
    print(f"{ts()} image saving: snapshots {'ON -> ' + args.snapshots if args.snapshots else 'OFF'}; "
          f"frame recording {'ON' if args.record else 'OFF'}", flush=True)
    print(f"voice: {'off' if not speaker.enabled else ('muted' if speaker.muted else 'on')}"
          f" ({args.voice}, volume {args.volume}); corridor {args.corridor}; persist {need}/{window}", flush=True)
    if args.snapshots:
        os.makedirs(args.snapshots, exist_ok=True)

    win = "SafeStep detection demo"
    # v9.17 (25 Nov run): without a TV / desktop login there may be no display. The picture is only for people
    # watching; warnings, sensors and Buddy do not need it. So: no window -> carry on without one.
    try:
        cv2.namedWindow(win, cv2.WINDOW_NORMAL)
        if args.fullscreen:
            cv2.setWindowProperty(win, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)
        else:
            cv2.resizeWindow(win, 1152, 648)
    except cv2.error as e:
        win = None
        print(f"{ts()} DISPLAY: no window could be opened ({str(e).strip().splitlines()[-1][-70:]}); running WITHOUT "
              f"a picture. Warnings, sensors and Buddy are unchanged. Stop with stop.sh.", flush=True)

    signal.signal(signal.SIGUSR1, lambda *a: speaker.toggle_mute())
    signal.signal(signal.SIGUSR2, lambda *a: (speaker.stop(), print("speech stopped", flush=True)))

    fps, prev, last_log, last_snap = 0.0, time.perf_counter(), time.perf_counter(), 0.0
    infer_avg = loop_avg = 0.0
    frames = 0
    health = HealthMonitor()

    def announce_health(events):
        for kind, p, msg in events:
            print(f"{ts()} HEALTH {kind.upper()}: {p} -> \"{msg}\" "
                  f"(brightness {health.last_stats[0]:.0f}, contrast {health.last_stats[1]:.0f}, "
                  f"change {health.last_stats[2]:.2f}, fps {fps:.1f})", flush=True)
            if DEMO_MODE:
                continue                             # demo mode: the HEALTH line above is the record; not spoken
            if kind == "problem":
                # camera failures are urgent (SafeStep is blind); "running slowly" is an ordinary warning
                speaker.say(msg, still_valid=lambda p=p: p in health.since,
                            priority=PRIO_WARNING if p == "slow" else PRIO_URGENT)
            else:
                speaker.say(msg, priority=PRIO_STATUS)

    # Degraded mode: anything that stops SafeStep from seeing or warning properly. Shown on screen
    # while it lasts, spoken when it starts/ends, and repeated as a reminder. Silence is never "clear".
    def current_problems():
        cur = {}
        for p in permanent_problems:
            cur[p.split(":")[0] + ":"] = p
        if sensors is not None:
            cur.update(sensors.problems())
        if audio.ok is False:
            cur["audio output:"] = f"audio: {audio.why}"
        return cur

    # Problems already announced at startup are known, so they are not announced a second time.
    # demo mode: no speaker -> DEGRADED / RECOVERED / reminder lines are still logged, nothing is said
    dm = DegradedManager(None if DEMO_MODE else speaker, reminder_s=args.degraded_reminder, known=current_problems())

    def update_degraded(now):
        return dm.update(now, current_problems()) + [HealthMonitor.MESSAGES[p] for p in health.active()]

    def on_unmute():
        # v7.5: started muted, problems were never heard. On unmute: confirm the voice works and say what is wrong.
        cur = list(current_problems().values()) + [HealthMonitor.MESSAGES[p] for p in health.active()]
        if cur and not DEMO_MODE:
            names = sorted({DegradedManager.component(c.split(":")[0] + ":") for c in current_problems()}
                           | {HealthMonitor.MESSAGES[p].rstrip(".") for p in health.active()})
            speaker.say(voice_text_unmute(names), priority=PRIO_WARNING)
        else:
            speaker.say("Voice on.", priority=PRIO_STATUS)
    speaker.on_unmute = on_unmute
    hb_last = 0.0
    t_started = time.monotonic()

    sensor_near_said = {}
    stage = collections.defaultdict(list)
    cum_x = cum_y = 0.0                              # v7.7: accumulated camera shift (image px)
    track_dist = {}                                  # tid -> (z or None, reason)
    fmask_seq, fmask = -1, None
    lab_hist, pair_lab, pair_why = LabHistory(), None, ""          # v9.2 P1
    alert_acks, voice_was_ok = collections.deque(), True           # v9.2 D1
    depth_ages = collections.deque(maxlen=300)

    while not stop["flag"]:
        t0 = time.perf_counter()
        ok, frame = cap.read()
        if not ok:
            # Do not exit silently: say so, keep trying to reconnect, keep the voice running.
            announce_health(health.update(None, time.monotonic(), fps))
            write_json_atomic(args.heartbeat_file, {   # alive, but blind: the supervisor must not restart us
                "t_mono": time.monotonic(), "pid": os.getpid(), "frames": frames, "fps": 0.0,
                "voice": "off" if not speaker.enabled else ("muted" if speaker.muted else "on"),
                "camera_problems": ["lost"], "uptime_s": round(time.monotonic() - t_started, 1)})
            cap.release()
            time.sleep(1.0)
            cap = cv2.VideoCapture(pipeline, cv2.CAP_GSTREAMER)
            if win is not None and cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                break
            continue
        t_cap = time.perf_counter()
        t_cap_mono = time.monotonic()               # v7.7: when cap.read() returned this frame
        stage["capture"].append((t_cap - t0) * 1000)
        announce_health(health.update(frame, time.monotonic(), fps if frames > 30 else None))
        chw, s, px, py = letterbox(frame, det.in_w, det.in_h)
        t1 = time.perf_counter()
        out = det.infer(chw)
        t2 = time.perf_counter()
        dets = postprocess(out, s, px, py, args.conf, args.iou, frame.shape[1], frame.shape[0])
        t_yolo = time.perf_counter()
        stage["yolo"].append((t_yolo - t_cap) * 1000)
        mono = time.monotonic()
        if recorder is not None:
            recorder.add(frame, mono)
        dx, dy = 0.0, 0.0
        if motion is not None:
            dx, dy, _ = motion.update(frame)
            cam_px += abs(dx) + abs(dy)
        cum_x += dx
        cum_y += dy
        if depth is not None and depth.wants(time.monotonic()):
            depth.submit(cv2.resize(frame, (depth.in_w, depth.in_h), interpolation=cv2.INTER_AREA),
                         t_cap_mono, (cum_x, cum_y))
        if fs is not None:
            lab, ran = fs.update(frame)
            if ran:
                lab_hist.add(t_cap_mono, (cum_x, cum_y), lab)       # v9.2 P1: labels of THIS frame
                floor_cands, floor_info = fo.floor_candidates(
                    lab, region, frame.shape[1], frame.shape[0], [d[:4] for d in dets],
                    near_frac=args.floor_near)
            elif dx or dy:      # reused from the previous frame: move with the camera
                floor_cands = [(*ObstacleFilter._shift(c[:4], dx, dy), c[4], c[5]) for c in floor_cands]
            dets = dets + floor_cands
        t_floor = time.perf_counter()
        stage["motion+floor"].append((t_floor - t_yolo) * 1000)
        now = time.perf_counter()
        if prio is not None:
            prio.set_frame(mono, cum_x, cum_y, fs.lab if fs is not None else None)
        for o_tid in flt.overdue(mono):              # v9.3 R1: no final report for 15 s -> treated as failed
            alert_acks.append((o_tid, flt.attempt_of(o_tid), "failed:no-report"))
        while alert_acks:                            # v9.2 D1: speech reports for the existing warnings
            a_tid, a_att, a_st = alert_acks.popleft()
            a_res = flt.delivery(a_tid, a_st, mono, attempt=a_att)    # v9.9 R: the reason is IN the report (a_st)
            if hz is not None and a_res in ("undone", "unspoken", "delivered"):
                hz.baseline_delivery(a_tid, a_res, mono, attempt=a_att)     # v9.4 C: the SAME attempt in both layers
            if a_res == "undone":
                print(f"{ts()} warning for track #{a_tid} NOT delivered ({a_st}): alert undone, the object will be "
                      f"alerted again while it is in the path", flush=True)
        voice_ok = speaker.enabled and not speaker.muted
        if voice_ok and not voice_was_ok:
            re_tids = flt.reevaluate_unspoken(mono)
            for r_tid in re_tids:
                if hz is not None:
                    hz.baseline_delivery(r_tid, "undone", mono)             # v9.3 R3
            n_re = len(re_tids)
            print(f"{ts()} voice is back: {n_re} obstruction(s) alerted while it was off are still in the path and "
                  f"will be evaluated again", flush=True)
        voice_was_ok = voice_ok
        alert = flt.update(dets, mono, (dx, dy), frame)
        stage["read2decision"].append((time.monotonic() - t_cap_mono) * 1000)
        if depth is not None:
            t_d = time.perf_counter()
            dstat = depth.health(mono)
            df = depth.latest() if dstat == "ok" else None
            if df is not None:
                depth_ages.append(mono - df.t_cap)
                if df.seq != fmask_seq:
                    fmask_seq = df.seq
                    pair_lab, pair_why = lab_hist.match(df.t_cap, df.shift) if fs is not None else (None, "no floor model")
                    if fs is not None and pair_lab is None and lab_hist.rejected % 20 == 1:
                        print(f"{ts()} depth map NOT paired with floor labels ({pair_why}); not used for proposals "
                              f"[{lab_hist.rejected} rejected, {lab_hist.matched} paired]", flush=True)
                    fmask = depth_est.floor_mask_for(pair_lab,
                                                     df.depth.shape[1], df.depth.shape[0])
            live = set()
            for t in flt.tracker.tracks:
                live.add(t.id)                 # history kept while the tracker keeps the track
                if t.missed:                   # (2026-11-14 fix: a one-frame miss wiped it -> never shown)
                    continue
                moved = 0.0
                info = None
                if df is not None:
                    ddx, ddy = cum_x - df.shift[0], cum_y - df.shift[1]
                    moved = abs(ddx) + abs(ddy)
                    if moved <= dist.max_shift_px and dist.last_seq.get(t.id) != df.seq:
                        z, info = depth_est.object_depth(df.depth, depth_est.shift_box(t.box, ddx, ddy),
                                                         frame.shape[1], frame.shape[0], fmask)
                        dist.observe(t.id, df, z)
                track_dist[t.id] = dist.estimate(t.id, mono, df, moved, dstat)
                if dlog is not None and info is not None:
                    dlog.write(json.dumps({
                        "t": round(mono, 4), "wall": time.strftime("%H:%M:%S"), "id": t.id,
                        "label": LABELS[t.cls], "box": [int(v) for v in t.box],
                        "in": flt.status.get(t.id, (None, ""))[0], "alerted": t.alerted,
                        "depth_seq": df.seq, "depth_t_cap": round(df.t_cap, 4),
                        "depth_age_s": round(mono - df.t_cap, 3), "moved_px": round(moved, 1),
                        "z_sample_m": None if dist.hist[t.id][-1][1] is None else round(dist.hist[t.id][-1][1], 3),
                        "sample": info, "z_shown_m": None if track_dist[t.id][0] is None else
                        round(track_dist[t.id][0], 3), "why": track_dist[t.id][1]}) + "\n")
            dist.forget_missing(live)
            for k in [k for k in track_dist if k not in live]:
                del track_dist[k]
            if propw is not None and df is not None and df.seq != propw.last_seq:
                propw.last_seq = df.seq             # v7.9: hand the new depth map to the proposal thread (no wait)
                # v9.2 P1: only a depth map with floor labels from the same moment is used
                (propw.offer if pair_lab is not None else (lambda *a, **k: None))(df, pair_lab, (cum_x, cum_y),
                            [{"id": t.id, "label": LABELS[t.cls], "box": [int(v) for v in t.box],
                              "decision": flt.decision.get(t.id, "") or ("in" if flt.status.get(t.id, (0,))[0]
                                                                         else "out")}
                             for t in flt.tracker.tracks if t.missed == 0])
            if hz is not None:                     # v8.0: shadow hazard decisions (never spoken)
                t_hz = time.perf_counter()                                                          # v9.2 L1
                hz.set_speech(args.hazard_speak, speaker.enabled and not speaker.muted, mono)      # v9.2 F5
                for hd in hz.update(mono, (cum_x, cum_y), (dx, dy), [{"id": t.id, "label": LABELS[t.cls], "box": [int(v) for v in t.box], "inside": bool(flt.status.get(t.id, (False,))[0]), "alerted": bool(t.alerted), "decision": flt.decision.get(t.id, "")} for t in flt.tracker.tracks if t.missed == 0],
                                    None if not alert else {"id": alert.id, "label": LABELS[alert.cls],
                                                            "box": [int(v) for v in alert.box],
                                                            "attempt": flt.attempt_of(alert.id)},
                                    propw.latest() if propw is not None else None, dstat, frame=frame):
                    if args.hazard_speak:
                        # 26 Nov: the depth layer has no label; it said "Obstacle" every time (32 of 39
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
                                  if args.location_wording else h_base)
                        if args.speak_distance:                       # v9.16.2: OFF by default
                            h_plain = h_text
                            h_text = spoken_with_distance(h_text, hd.get("z"), True, args.distance_scale,
                                                          lambda c: vcache is not None and voice_cache.cached(c),
                                                          hd["kind"])
                            print(f"{ts()} DISTANCE hazard P{hd['ptrack']}: estimate {hd.get('z')} m x "
                                  f"{args.distance_scale:g} -> \"{h_text}\""
                                  + ("" if h_text != h_plain else "  (no distance added)"), flush=True)
                        if args.guide and args.location_wording:      # v9.17: OFF by default
                            g_where = where_in_route(hd["box"], corridor, frame.shape[1])
                            g_side, g_rep = guide_side(hd["box"], g_where, fs, flt, sensors,
                                                       frame.shape[1], frame.shape[0])
                            g_plain = h_text
                            h_text = spoken_with_guidance(h_text, g_side, True,
                                                          lambda c: vcache is not None and voice_cache.cached(c),
                                                          hd["kind"])
                            print(f"{ts()} GUIDE hazard P{hd['ptrack']} ({g_where}): side {g_side} lanes {g_rep} -> "
                                  f"\"{h_text}\"" + ("" if h_text != g_plain else "  (pause kept)"), flush=True)
                        speaker.say(h_text,
                                    still_valid=finish_once_started(      # v9.6 K: once started, it is finished
                                        lambda pid=hd["ptrack"]: hz.track_active(pid, time.monotonic())),
                                    priority=hazard_priority(hd["kind"]), protect_s=OBSTACLE_PROTECT_S,
                                    on_result=lambda st, pid=hd["ptrack"], aid=hd.get("attempt"):
                                    hz.ack(pid, st, aid))       # v9.2 F5, F6; v9.5 A: + the attempt number
                    hz_flash = (mono, f"{'SAID' if args.hazard_speak else 'SHADOW would say'} ({hd['kind']}): "
                                      f"obstacle ahead  [{hd['reason'][:40]}]")
                    print(f"{ts()} hazard shadow WOULD SAY ({hd['kind']}) P{hd['ptrack']} z~{hd['z']:.2f} (relative) "
                          f"box {hd['box']}: {hd['reason']}", flush=True)
            if hz is not None:                     # v9.2 L1: the layer's own time, and frame read -> hazard decisions
                stage["hazard"].append((time.perf_counter() - t_hz) * 1000)
                stage["read2hazard"].append((time.monotonic() - t_cap_mono) * 1000)
            stage["depth_use"].append((time.perf_counter() - t_d) * 1000)
        if dec_log is not None:                      # v7.6b DEV: per-frame track decisions (precise timestamps)
            new_rev = flt.tracker.revive_log[dec_rev[0]:] if len(flt.tracker.revive_log) >= dec_rev[0] \
                else flt.tracker.revive_log
            dec_rev[0] = len(flt.tracker.revive_log)
            dec_log.write(json.dumps({
                "i": frames, "t": round(mono, 4),
                "wall": time.strftime("%H:%M:%S") + f".{int((time.time() % 1) * 1000):03d}",
                "n_dets": len(dets), "shift": [round(dx, 1), round(dy, 1)],
                "tracks": [{"id": t.id, "label": LABELS[t.cls], "det": LABELS[t.labels[-1][0]],
                            "conf": round(t.labels[-1][1], 3), "box": [int(v) for v in t.box],
                            "in": flt.status.get(t.id, (None, ""))[0], "why": flt.status.get(t.id, (None, ""))[1],
                            "decision": flt.decision.get(t.id, ""), "alerted": t.alerted,
                            "n_ev": sum(1 for ts, i_ in t.evidence if i_ and mono - ts <= flt.persist_s),
                            "z_est": None if t.id not in track_dist or track_dist[t.id][0] is None
                            else round(track_dist[t.id][0], 2),
                            "z_why": track_dist.get(t.id, (None, "depth off"))[1]}
                           for t in flt.tracker.tracks if t.missed == 0],
                "revive": [list(e) for e in new_rev],
                "alert": None if not alert else {"id": alert.id, "label": LABELS[alert.cls],
                                                 "box": [int(v) for v in alert.box]}}) + "\n")
        stage["filter"].append((time.perf_counter() - now) * 1000)
        while flt.reid_log:
            rt, rtid, rwhy = flt.reid_log.pop(0)
            print(f"{ts()} NOT REPEATED track #{rtid}: same obstacle seen again "
                  f"after camera motion ({rwhy})", flush=True)
        if label_log is not None:
            wall = time.strftime("%H:%M:%S") + f".{int((time.time() % 1) * 1000):03d}"
            for x1_, y1_, x2_, y2_, c_, cf_ in dets:     # 26 Nov: EVERY detection, to tune the threshold
                if c_ < 80:
                    label_log.write(json.dumps({
                        "t": round(mono, 3), "wall": wall, "det": COCO[c_], "conf": round(float(cf_), 3),
                        "box": [int(x1_), int(y1_), int(x2_), int(y2_)],
                        "named": bool((naming["name_classes"] is None or COCO[c_] in naming["name_classes"])
                                      and cf_ >= naming["per_class"].get(COCO[c_], naming["default_conf"]))}) + "\n")
            for t in flt.tracker.tracks:
                if t.missed == 0 and t.cls < 80:
                    fl, fc = t.labels[-1]
                    votes = collections.Counter(c for c, _ in t.labels)
                    label_log.write(json.dumps({
                        "t": round(mono, 3), "wall": wall, "id": t.id, "frame_label": COCO[fl],
                        "conf": round(fc, 3), "major": COCO[t.cls],
                        "share": round(votes[t.cls] / len(t.labels), 2), "n": len(t.labels),
                        "inside": flt.status.get(t.id, (False, ""))[0], "alerted": t.alerted,
                        "box": [int(v) for v in t.box]}) + "\n")
        if alert:
            text, why = spoken_text(alert.labels, alert.cls, naming["default_conf"], naming["agreement"],
                                    naming["per_class"], naming["min_frames"], naming["name_classes"])
            if alert.cls == 80:                      # 26 Nov: a floor-region obstacle has no label of its own
                a_bl = borrow_label(alert.box, dets, naming)
                if a_bl:
                    text, why = (f"Possible obstacle: {a_bl[0]}", f"floor region; the detector's label of the "
                                 f"same place: {a_bl[0]} {a_bl[1]:.2f} (overlap {a_bl[2]:.0%})")
            reason = flt.status.get(alert.id, (True, ""))[1]
            kind, detail = flt.last_repeat
            print(f"{ts()} ALERT track #{alert.id} {LABELS[alert.cls]} box={alert.box} "
                  f"({reason}) naming: {why} | repeat-check: {kind.upper()}: {detail}"
                  + ("" if depth is None else
                     " | est. camera-axis depth: " + (f"{track_dist[alert.id][0]:.2f} m (unverified estimate, not spoken)"
                     if track_dist.get(alert.id, (None,))[0] is not None
                     else f"unknown ({track_dist.get(alert.id, (None, 'no sample'))[1]})")), flush=True)
            if args.location_wording:
                text = guidance_text(text, where_in_route(alert.box, corridor, frame.shape[1]))
            if args.speak_distance:                                   # v9.16.2: OFF by default
                a_plain, a_z = text, track_dist.get(alert.id, (None,))[0]
                text = spoken_with_distance(text, a_z, True, args.distance_scale,
                                            lambda c: vcache is not None and voice_cache.cached(c))
                print(f"{ts()} DISTANCE track #{alert.id}: estimate {a_z} m x {args.distance_scale:g} -> "
                      f"\"{text}\"" + ("" if text != a_plain else "  (no distance added)"), flush=True)
            if args.guide and args.location_wording:                  # v9.17: OFF by default
                g_where = where_in_route(alert.box, corridor, frame.shape[1])
                g_side, g_rep = guide_side(alert.box, g_where, fs, flt, sensors, frame.shape[1], frame.shape[0])
                g_plain = text
                text = spoken_with_guidance(text, g_side, True,
                                            lambda c: vcache is not None and voice_cache.cached(c))
                print(f"{ts()} GUIDE track #{alert.id} ({g_where}): side {g_side} lanes {g_rep} -> \"{text}\""
                      + ("" if text != g_plain else "  (pause kept)"), flush=True)
            speaker.say(text, still_valid=finish_once_started(lambda tid=alert.id: flt.is_active(tid)),   # v9.13 C1
                        priority=PRIO_WARNING,
                        protect_s=OBSTACLE_PROTECT_S,
                        on_result=lambda st, tid=alert.id, att=flt.attempt_of(alert.id):
                        alert_acks.append((tid, att, st)))                                         # v9.2 D1, v9.4 C
        # ESP32 distance sensors: shown and logged on their own; NOT combined with camera warnings.
        snap = sensors.update(mono) if sensors is not None else None
        if sensors is not None and args.sensor_voice:
            # v9.15 S: nothing is requested while the voice is off, and every request reports back (res:<key>)
            for s_text, s_key, s_log in sensor_speech(sensors, mono, sensor_near_said,
                                                      voice_off=speaker.muted or not speaker.enabled):
                print(f"{ts()} {s_log}", flush=True)
                if s_text is None:
                    continue
                speaker.say(s_text, priority=PRIO_URGENT,                                       # v9.13 C1
                            still_valid=finish_once_started(lambda k=s_key: sensor_still(sensors, k)),
                            on_result=lambda st, k=s_key, a=sensor_near_said.get("att:" + s_key), dd=sensor_near_said:
                            dd.setdefault("res:" + k, []).append([a, st]))
        problems = update_degraded(mono)
        t_draw = time.perf_counter()
        inst = 1.0 / max(now - prev, 1e-6)
        prev = now
        fps = inst if frames == 0 else 0.9 * fps + 0.1 * inst
        infer_avg = 0.9 * infer_avg + 0.1 * (t2 - t1) * 1000 if frames else (t2 - t1) * 1000
        loop_avg = 0.9 * loop_avg + 0.1 * (now - t0) * 1000 if frames else (now - t0) * 1000
        draw(frame, dets, flt, fps, infer_avg, loop_avg, speaker)
        if depth is not None:
            for t in flt.tracker.tracks:
                if t.missed or t.id not in track_dist:
                    continue
                z, zwhy = track_dist[t.id]
                if DEMO_MODE and z is None:
                    continue                         # demo mode: no reading -> nothing is shown
                txt = (f"~{z:.1f} m" if DEMO_MODE else f"~{z:.1f} m est.") if z is not None else "dist ?"
                (tw, th), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)
                x1, y2 = int(t.box[0]), int(min(frame.shape[0] - 40, t.box[3] - 6))
                cv2.rectangle(frame, (x1, y2 - th - 6), (x1 + tw + 6, y2 + 2), (40, 40, 40), -1)
                cv2.putText(frame, txt, (x1 + 3, y2 - 3), cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                            (255, 255, 0) if z is not None else (180, 180, 180), 2)
            dstat = depth.status
            df = depth.latest()
            dline = (f"DEPTH {dstat.upper()}" + (f": {depth.why}" if depth.why else "")
                     + (f" | {len(depth.ms_hist) and np.median(depth.ms_hist):.0f} ms, age "
                        f"{mono - df.t_cap:.2f} s" if df is not None else "")
                     + " | ESTIMATES (camera-axis, not measured, not spoken)")
            if not DEMO_MODE:
                cv2.putText(frame, dline[:120], (10, 92 if not problems else 128), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                            (255, 255, 0) if dstat == "ok" else (0, 165, 255), 2)
        # v7.2 is NOT validated: say so on every frame
        h_ = frame.shape[0]
        cv2.rectangle(frame, (0, h_ - 34), (frame.shape[1], h_), (0, 110, 200), -1)
        cv2.putText(frame, DEMO_LABEL if DEMO_MODE else VERSION_LABEL, (10, h_ - 10), cv2.FONT_HERSHEY_SIMPLEX,
                    0.65, (255, 255, 255), 2)
        if problems and not DEMO_MODE:
            cv2.rectangle(frame, (0, 70), (frame.shape[1], 110), (0, 0, 180), -1)
            cv2.putText(frame, ("DEGRADED - not fully working: " + "; ".join(problems))[:118],
                        (10, 98), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
        if snap is not None:
            y = 130
            cv2.rectangle(frame, (frame.shape[1] - 330, y - 22), (frame.shape[1], y + 4 + 22 * 5), (0, 0, 0), -1)
            cv2.putText(frame, "Close-range sensors" if DEMO_MODE
                        else f"ESP32 sensors (separate from camera): {snap['link']}",
                        (frame.shape[1] - 325, y), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)
            for k in sorted(snap["sensors"]):
                sv = snap["sensors"][k]
                y += 22
                txt = f"S{k} {sv['label']:<5} " + (f"{sv['mm']} mm" if sv["state"] == "ok" else "--" if DEMO_MODE
                                                    else f"unknown ({SensorMonitor.STATE_TEXT[sv['state']]})")
                col = ((0, 0, 255) if sv["state"] == "ok" and sv["mm"] < sensors.near_mm else
                       (255, 255, 255) if sv["state"] == "ok" else
                       (160, 160, 160) if DEMO_MODE else (0, 165, 255))
                cv2.putText(frame, txt, (frame.shape[1] - 325, y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, col, 1)
        if propw is not None:
            lp = propw.latest()
            if lp is not None and mono - lp["t_cap"] <= 1.0:
                pdx, pdy = cum_x - lp["shift"][0], cum_y - lp["shift"][1]
                for p in lp["props"]:
                    if not p["in_path"]:
                        continue
                    x1, y1, x2, y2 = (int(v) for v in ObstacleFilter._shift(p["box"], pdx, pdy))
                    cv2.rectangle(frame, (x1, y1), (x2, y2), (255, 0, 200), 2)
                    cv2.putText(frame, f"P z{p['z']:.1f} h{p['h_max']:.2f}", (x1 + 2, y2 - 6),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 200), 2)
            if hz is not None:
                if mono - hz_flash[0] <= 2.0:
                    cv2.putText(frame, hz_flash[1], (10, 150), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 0, 200), 2)
                if not DEMO_MODE:
                    cv2.putText(frame, f"hazard layer: {hz.state[:60]}", (10, frame.shape[0] - 70),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 200), 1)
            if not DEMO_MODE:
                cv2.putText(frame, "magenta P = depth-geometry proposal (log only, never spoken)"
                            + (f" - OFF: {propw.failed}" if propw.failed else ""),
                            (10, frame.shape[0] - 52), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 200), 1)
        if fs is not None:
            fo.floor_outline(frame, fs.lab)
            cv2.putText(frame, "floor: green outline = floor, orange = step/stairs"
                        + ("" if DEMO_MODE else " (model estimate)"),
                        (10, frame.shape[0] - 34), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (60, 200, 60), 1)
        if args.snapshots:
            if alert:
                cv2.imwrite(os.path.join(args.snapshots, f"alert_{time.strftime('%H%M%S')}_t{alert.id}.jpg"), frame)
            if now - last_snap >= 2.0:
                cv2.imwrite(os.path.join(args.snapshots, "latest.jpg"), frame)
                last_snap = now
        frames += 1
        if win is not None:
            cv2.imshow(win, frame)
            key = cv2.waitKey(1) & 0xFF
        else:
            key = 255
        if key in (ord("q"), 27):
            print(f"{ts()} QUIT: key {'q' if key == ord('q') else 'Esc'} pressed in the SafeStep window", flush=True)
            break
        if key == ord("m"):
            speaker.toggle_mute()
        if key == ord("s"):
            speaker.stop()
            print(f"{ts()} speech stopped", flush=True)
        if link is not None:
            t_link = time.perf_counter()
            if key == ord("t"):                       # push-to-talk: stop buddy chat, tell the buddy
                speaker.stop_chat()
                link.send_event("ptt")
            elif key in (ord("r"), ord("i"), ord("d")):
                link.send_event("cmd", name={ord("r"): "repeat", ord("i"): "status", ord("d"): "scene"}[key])
            link.poll(speaker, PRIO_CHAT, PRIO_STATUS)
            if mono - link.last_pub >= 0.5:
                cam_now = health.active()
                st_ = buddy_link.build_state(
                    mono, VERSION_LABEL, fps, speaker, flt, LABELS,
                    lambda t: spoken_text(t.labels, t.cls, naming["default_conf"], naming["agreement"],
                                          naming["per_class"], naming["min_frames"], naming["name_classes"]),
                    frame.shape[1], cam_now, problems, snap, PRIO_WARNING)
                if DEMO_MODE:                          # finer position + the estimate, if there is one
                    demo_enrich(st_.get("objects") or [], flt.tracker.tracks, frame.shape[1], track_dist)
                if hz is not None:                     # v9.0 RC: unnamed in-path obstructions from the hazard layer
                    try:
                        # 26 Nov: a depth-layer thing that is the same place as a tracked object is that
                        # object (not counted twice); the others take a label under the naming rule.
                        hz_objs = [o for o in hz.state_objects(frame.shape[1], mono)
                                   if not (o.get("box") and covered_by(
                                       o["box"], [t.box for t in flt.tracker.tracks if not t.missed]))]
                        for o in hz_objs:
                            o_bl = borrow_label(o["box"], dets, naming) if o.get("box") else None
                            if o_bl:
                                o["name"] = o_bl[0]
                        st_["objects"] = (st_.get("objects") or []) + hz_objs
                        st_["hazard_layer"] = hz.state
                    except Exception:  # noqa: BLE001
                        pass
                if args.guide:                         # v9.17: what Buddy needs to answer "can you guide me"
                    try:
                        g_in = [t for t in flt.tracker.tracks
                                if t.missed == 0 and flt.status.get(t.id, (False, ""))[0]]
                        g_t = max(g_in, key=lambda t: t.box[3]) if g_in else None      # the nearest base
                        g_box = g_t.box if g_t is not None else (0, 0, frame.shape[1], int(0.75 * frame.shape[0]))
                        g_where = where_in_route(g_box, corridor, frame.shape[1]) if g_t is not None else None
                        g_side, g_rep = guide_side(g_box, g_where or "ahead", fs, flt, sensors,
                                                   frame.shape[1], frame.shape[0])
                        g_name = None
                        if g_t is not None:
                            g_txt = spoken_text(g_t.labels, g_t.cls, naming["default_conf"], naming["agreement"],
                                                naming["per_class"], naming["min_frames"], naming["name_classes"])[0]
                            g_name = (g_txt.split(":", 1)[1].strip() if g_txt.startswith("Possible obstacle:")
                                      else "step or stairs" if "stairs" in g_txt else None)
                        st_["guide"] = {"obstacle": g_t is not None, "name": g_name, "where": g_where,
                                        "side": g_side if g_t is not None and g_name != "step or stairs" else None,
                                        "lanes": g_rep}
                    except Exception:  # noqa: BLE001
                        pass
                link.publish(mono, st_)
            stage["buddy_link"].append((time.perf_counter() - t_link) * 1000)
        stage["draw+show"].append((time.perf_counter() - t_draw) * 1000)
        stage["loop"].append((time.perf_counter() - t0) * 1000)
        if mono - hb_last >= 1.0:                    # v7.5: liveness + voice state for the supervisor
            hb_last = mono
            write_json_atomic(args.heartbeat_file, {
                "t_mono": mono, "pid": os.getpid(), "frames": frames, "fps": round(fps, 1),
                "voice": "off" if not speaker.enabled else ("muted" if speaker.muted else "on"),
                "camera_problems": sorted(health.active()), "degraded": len(problems),
                "keepalive": None if keepalive is None else keepalive.alive(),
                "audio_ok": audio.ok, "uptime_s": round(mono - t_started, 1),
                "depth": None if depth is None else depth.status})
        if now - last_log >= 2.0:
            st_txt = " ".join(f"{k}={np.median(v):.1f}" for k, v in stage.items() if v)
            stage.clear()
            sen_txt = ""
            if snap is not None:
                sen_txt = " sensors=" + snap["link"] + ":" + ",".join(
                    f"S{k}={v['mm'] if v['state'] == 'ok' else v['state']}" for k, v in sorted(snap["sensors"].items()))
            parts = []
            for t in flt.tracker.tracks:
                if t.missed == 0 and t.id in flt.status:
                    inside, reason = flt.status[t.id]
                    parts.append(f"#{t.id} {LABELS[t.cls]}:{'IN' if inside else 'out'}"
                                 f"{'/alerted' if t.alerted else ''} ({reason})")
            print(f"{ts()} fps={fps:.1f} infer_ms={infer_avg:.1f} loop_ms={loop_avg:.1f} objects={len(dets)}"
                  f" stages_ms[{st_txt}]{sen_txt} degraded={len(problems)}"
                  f" voice={'off' if not speaker.enabled else ('muted' if speaker.muted else 'on')}"
                  f" spoken={speaker.spoken} stale={speaker.dropped_stale} left={speaker.dropped_invalid}"
                  f" cut={speaker.cut_short} cam_px={cam_px:.0f}"
                  + (f" seg_ms={fs.ms:.1f} floor_cands={len(floor_cands)}"
                     f" floor_why={sorted({r[0] for r in floor_info})}" if fs is not None else "")
                  + ("" if depth is None else
                     f" depth={depth.status} done={depth.n_done} bad={depth.n_bad} replaced={depth.n_replaced}"
                     f" depth_ms={np.median(depth.ms_hist) if depth.ms_hist else 0:.1f}"
                     f" depth_age_med={np.median(depth_ages) if depth_ages else -1:.2f}"
                     f" dist=[{', '.join(f'#{k}:' + (f'{v[0]:.1f}' if v[0] is not None else v[1]) for k, v in sorted(track_dist.items()))}]")
                  + " | " + "; ".join(parts), flush=True)
            last_log = now
            cam_px = 0.0

    speaker.close()
    if depth is not None:
        depth.close()
        if prio is not None:
            print(f"{ts()} {prio.summary()}", flush=True)
    if hz is not None:
        print(f"{ts()} {hz.summary()}", flush=True)
        hz.close()
    if propw is not None:
        print(f"{ts()} {propw.summary()}", flush=True)
        propw.close()
    if dlog is not None:
        dlog.close()
    if keepalive is not None:
        keepalive.close()
    write_json_atomic(args.heartbeat_file, {"t_mono": time.monotonic(), "pid": os.getpid(), "stopped": True,
                                            "voice": "muted" if speaker.muted else "on"})
    if link is not None:
        link.close()
    if recorder is not None:
        recorder.close()
        print(f"recorded {recorder.index} frames ({recorder.dropped} dropped) in {recorder.folder}", flush=True)
    if dec_log is not None:
        dec_log.close()
    cap.release()
    cv2.destroyAllWindows()
    print(f"stopped after {frames} frames; suppressed: {dict(flt.suppressed)}", flush=True)


if __name__ == "__main__":
    main()

