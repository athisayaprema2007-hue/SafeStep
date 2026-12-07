"""SafeStep v7.7 DEV: camera depth -> ESTIMATED distance of each tracked obstacle. Display and logging ONLY.

Model: Depth Anything V2 Metric Indoor Small (depth-anything/Depth-Anything-V2-Metric-Indoor-Small-hf, revision
8078d68a, Apache-2.0), exported to ONNX at 518x294 and built as a TensorRT FP16 engine. Output: metres, PLANAR depth
along the camera's optical axis (the model was trained on Hypersim depth converted to planar z), max 20 m.

What a number here is and is not:
- It is the model's estimate of camera-axis depth (z) of the nearest surface inside the object's box.
- It is NOT the distance from the wearer: z ignores the sideways angle of the ray and the camera's position on the
  body. It is NOT a measurement: the model was trained on a different camera, and the Lenovo webcam's field of view
  and mounting tilt change its scale. No correction factor is applied (none has been measured).
- Missing, stale (> max_age_s), camera-moving, too-few-pixels or unstable estimates are UNKNOWN (None), never a
  guess. Nothing here can stop a warning: the obstacle pipeline never waits for depth.

Alignment: the depth input is the WHOLE camera frame resized (no crop, no letterbox) to 518x294, so a frame pixel
(x, y) maps to (x * 518 / W, y * 294 / H). The floor map is also whole-frame, so it is resized to the same grid.
Each depth map carries the capture time (time.monotonic() right after cap.read() returned) of the frame it came
from, and the accumulated camera shift at that time, so boxes from later frames are moved back before sampling.
"""
import collections
import threading
import time

import numpy as np

try:
    import cv2
except ImportError:          # unit tests without OpenCV
    cv2 = None

MEAN = np.array([0.485, 0.456, 0.406], np.float32)
STD = np.array([0.229, 0.224, 0.225], np.float32)
FLOOR = 1                    # floor_obstacles label value


def preprocess(small_bgr):
    """small_bgr: the frame already resized to the engine's input size (BGR uint8) -> 3xHxW float32."""
    rgb = small_bgr[:, :, ::-1].astype(np.float32) * (1.0 / 255.0)
    return np.ascontiguousarray(((rgb - MEAN) / STD).transpose(2, 0, 1))


class DepthFrame:
    __slots__ = ("depth", "t_cap", "t_done", "ms", "shift", "seq", "valid_frac")

    def __init__(self, depth, t_cap, t_done, ms, shift, seq, valid_frac):
        self.depth, self.t_cap, self.t_done, self.ms = depth, t_cap, t_done, ms
        self.shift, self.seq, self.valid_frac = shift, seq, valid_frac


class DepthWorker:
    """Runs the depth engine on its own thread, on the LATEST submitted frame only (one slot, replaced; never a
    queue), at most `hz` times per second. Never raises into the caller. status: loading / ok / failed / stalled."""

    def __init__(self, make_engine, hz=5.0, log=print, clock=time.monotonic, stall_s=3.0, max_depth=20.0):
        self.make_engine, self.period, self.log, self.clock = make_engine, 1.0 / max(hz, 0.1), log, clock
        self.stall_s, self.max_depth = stall_s, max_depth
        self.status, self.why = "loading", ""
        self.in_w = self.in_h = None
        self._slot, self._lock, self._ev = None, threading.Lock(), threading.Event()
        self._latest = None
        self.busy_since = None
        self.last_submit = -1e9
        self.n_submit = self.n_done = self.n_replaced = self.n_bad = 0
        self.ms_hist = collections.deque(maxlen=200)
        self._stop = False
        self.thread = threading.Thread(target=self._run, name="depth", daemon=True)
        self.thread.start()

    # --- main thread ------------------------------------------------------------------------------------
    def wants(self, now):
        """True when a new frame should be submitted (engine ready, rate allows). Cheap; call every frame."""
        return (self.status == "ok" and self.busy_since is None and now - self.last_submit >= self.period)

    def submit(self, small_bgr, t_cap, shift):
        with self._lock:
            if self._slot is not None:
                self.n_replaced += 1
            self._slot = (small_bgr, t_cap, shift)
        self.last_submit = self.clock()
        self.n_submit += 1
        self._ev.set()

    def latest(self):
        return self._latest

    def health(self, now):
        """Updates and returns status; 'stalled' when one inference has taken longer than stall_s."""
        if self.status == "ok" and self.busy_since is not None and now - self.busy_since > self.stall_s:
            self.status, self.why = "stalled", f"one depth inference running for {now - self.busy_since:.1f} s"
            self.log(f"DEPTH STALLED: {self.why}; distances shown as unknown, warnings unaffected")
        return self.status

    def close(self):
        self._stop = True
        self._ev.set()

    # --- worker thread ----------------------------------------------------------------------------------
    def _run(self):
        try:
            eng = self.make_engine()
            self.in_h, self.in_w = eng.in_h, eng.in_w
            self.status = "ok"
            self.log(f"depth: engine ready ({self.in_w}x{self.in_h}), at most {1 / self.period:.0f} per second")
        except BaseException as e:           # includes the SystemExit raised by TRTDetector on CUDA errors
            self.status, self.why = "failed", f"engine load: {e.__class__.__name__}: {e}"
            self.log(f"DEPTH FAILED: {self.why}; distances unknown, warnings unaffected")
            return
        seq = 0
        while not self._stop:
            self._ev.wait(1.0)
            self._ev.clear()
            with self._lock:
                job, self._slot = self._slot, None
            if job is None:
                continue
            small, t_cap, shift = job
            self.busy_since = self.clock()
            t_p = time.perf_counter()              # real compute time, whatever clock is injected
            try:
                out = eng.infer(preprocess(small))
                depth = np.array(out, dtype=np.float32).reshape(self.in_h, self.in_w)    # copy: infer reuses
            except BaseException as e:
                self.status, self.why = "failed", f"inference: {e.__class__.__name__}: {e}"
                self.busy_since = None
                self.log(f"DEPTH FAILED: {self.why}; distances unknown, warnings unaffected")
                return
            t_done = self.clock()
            ms = (time.perf_counter() - t_p) * 1000
            self.busy_since = None
            if self.status == "stalled":
                self.status, self.why = "ok", ""
                self.log("depth: recovered after a stall")
            ok = np.isfinite(depth) & (depth > 0.05) & (depth < self.max_depth * 0.999)
            vf = float(ok.mean())
            depth[~ok] = np.nan
            seq += 1
            self.n_done += 1
            self.ms_hist.append(ms)
            if vf < 0.5:
                self.n_bad += 1                   # implausible output: keep it out of use entirely
                continue
            self._latest = DepthFrame(depth, t_cap, t_done, ms, shift, seq, vf)


def floor_mask_for(lab, dw, dh):
    """Floor label map (whole frame, any size) -> boolean floor mask on the depth grid, or None."""
    if lab is None or cv2 is None:
        return None
    m = (lab == FLOOR).astype(np.uint8)
    return cv2.resize(m, (dw, dh), interpolation=cv2.INTER_NEAREST).astype(bool)


def object_depth(depth, box, frame_w, frame_h, floor_mask=None, min_px=40, near_band=1.15):
    """Nearest-surface camera-axis depth inside `box` (frame pixels) -> (z_m or None, info).
    Background contamination: a box around an object also contains what is behind it (farther) and the floor in
    front of / under it. Floor pixels (from the floor map) are dropped; then the NEAREST cluster is kept: values
    within `near_band` x the 20th percentile (+5 cm). Its median is the estimate. The box is shrunk at the sides
    and top (borders are often background)."""
    dh, dw = depth.shape
    sx, sy = dw / float(frame_w), dh / float(frame_h)
    x1, y1, x2, y2 = box[:4]
    bw, bh = x2 - x1, y2 - y1
    x1, x2 = x1 + 0.15 * bw, x2 - 0.15 * bw
    y1, y2 = y1 + 0.10 * bh, y2 - 0.03 * bh
    c1, c2 = int(max(0, np.floor(x1 * sx))), int(min(dw, np.ceil(x2 * sx)))
    r1, r2 = int(max(0, np.floor(y1 * sy))), int(min(dh, np.ceil(y2 * sy)))
    if c2 - c1 < 2 or r2 - r1 < 2:
        return None, {"why": "box too small or outside the depth image"}
    patch = depth[r1:r2, c1:c2]
    keep = np.isfinite(patch)
    n_floor = 0
    if floor_mask is not None:
        fm = floor_mask[r1:r2, c1:c2]
        n_floor = int((fm & keep).sum())
        keep &= ~fm
    vals = patch[keep]
    if vals.size < min_px:
        return None, {"why": f"too few usable pixels ({vals.size}, floor removed {n_floor})", "n": int(vals.size)}
    p20 = float(np.percentile(vals, 20))
    near = vals[vals <= p20 * near_band + 0.05]
    if near.size < min_px // 2:
        return None, {"why": f"no consistent nearest surface ({near.size} px)", "n": int(near.size)}
    z = float(np.median(near))
    return z, {"n": int(vals.size), "n_near": int(near.size), "n_floor": n_floor, "p20": round(p20, 3),
               "spread": round(float(np.percentile(near, 90) - np.percentile(near, 10)), 3)}


class DistanceTracker:
    """Per-track history of estimates -> a displayed value only when fresh and stable; otherwise unknown + why."""

    def __init__(self, max_age_s=0.6, max_shift_px=40.0, window_s=2.0, need=3, max_ratio=1.25):
        self.max_age_s, self.max_shift_px, self.window_s = max_age_s, max_shift_px, window_s
        self.need, self.max_ratio = need, max_ratio
        self.hist = {}               # tid -> deque[(t_cap, z)]
        self.last_seq = {}           # tid -> depth seq last sampled (one sample per depth frame)

    def observe(self, tid, dframe, z):
        if self.last_seq.get(tid) == dframe.seq:
            return
        self.last_seq[tid] = dframe.seq
        self.hist.setdefault(tid, collections.deque(maxlen=8)).append((dframe.t_cap, z))

    def estimate(self, tid, now, dframe, moved_px, status="ok"):
        """-> (z_m or None, reason). `moved_px`: camera shift since the depth frame was captured."""
        if status != "ok":
            return None, f"depth {status}"
        if dframe is None:
            return None, "no depth yet"
        age = now - dframe.t_cap
        if age > self.max_age_s:
            return None, f"stale ({age:.1f} s)"
        if moved_px > self.max_shift_px:
            return None, f"camera moving ({moved_px:.0f} px)"
        h = [(t, z) for t, z in self.hist.get(tid, ()) if z is not None and now - t <= self.window_s]
        if len(h) < self.need:
            return None, f"warming up ({len(h)}/{self.need})"
        zs = [z for _, z in h[-self.need:]]
        if max(zs) / max(min(zs), 1e-3) > self.max_ratio:
            return None, f"unstable ({min(zs):.1f}-{max(zs):.1f} m)"
        return float(np.median(zs)), "ok"

    def forget_missing(self, live_ids):
        for tid in list(self.hist):
            if tid not in live_ids:
                self.hist.pop(tid, None)
                self.last_seq.pop(tid, None)


def shift_box(box, dx, dy):
    return (box[0] - dx, box[1] - dy, box[2] - dx, box[3] - dy)
