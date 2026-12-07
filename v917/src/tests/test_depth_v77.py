#!/usr/bin/env python3
"""v7.7 DEV depth tests (SYNTHETIC depth maps and a FAKE engine; no camera, no GPU). They check the software rules
only (alignment, background/floor rejection, unknown when stale/moving/unstable, latest-frame worker, failures),
NOT whether the model's distances are right - that needs tape-measured distances."""
import _buildroot  # v9.2 F7: provenance + exit status
import os
import sys
import threading
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import depth_est as de  # noqa: E402

W, H, DW, DH = 1280, 720, 518, 294
fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{info}]"), flush=True)
    fails += 0 if cond else 1


def to_d(x, y):
    return int(x * DW / W), int(y * DH / H)


def scene(obj_box=(500, 300, 760, 640), z_obj=2.0, z_bg=5.0, floor_z=True):
    """Background wall at z_bg; floor in the lower part getting nearer towards the bottom; an object at z_obj."""
    d = np.full((DH, DW), z_bg, np.float32)
    lab = np.zeros((72, 128), np.uint8)
    fy = int(0.55 * DH)
    if floor_z:
        for r in range(fy, DH):                       # floor: 4 m at the horizon line -> 1.0 m at the bottom
            d[r, :] = 4.0 - 3.0 * (r - fy) / (DH - fy)
        lab[int(0.55 * 72):, :] = de.FLOOR
    x1, y1 = to_d(obj_box[0], obj_box[1])
    x2, y2 = to_d(obj_box[2], obj_box[3])
    d[y1:y2, x1:x2] = z_obj
    lab[int(obj_box[1] * 72 / H):int(obj_box[3] * 72 / H), int(obj_box[0] * 128 / W):int(obj_box[2] * 128 / W)] = 0
    return d, lab


# 1. alignment + background rejection: the box is drawn LARGER than the object (background inside it)
d, lab = scene()
loose = (440, 250, 820, 660)                           # 60 px of 5 m wall/floor around the 2 m object
fm = de.floor_mask_for(lab, DW, DH)
z, info = de.object_depth(d, loose, W, H, fm)
check(f"1 loose box around a 2.0 m object in front of a 5 m wall: estimate {z} ({info})",
      z is not None and abs(z - 2.0) < 0.05, info)

# 2. floor in front of the object: nearer than the object, inside the box bottom. With the floor map it is removed.
d, lab = scene(obj_box=(540, 430, 740, 520))            # a low object (e.g. a box on the floor)
box_with_floor = (540, 430, 740, 715)                  # box reaches 195 px of floor below it
z_f, i_f = de.object_depth(d, box_with_floor, W, H, de.floor_mask_for(lab, DW, DH))
z_nf, i_nf = de.object_depth(d, box_with_floor, W, H, None)
check(f"2 floor inside the box: with floor map {z_f} m (want 2.0), without {z_nf} m (floor pulls it nearer)",
      z_f is not None and abs(z_f - 2.0) < 0.05 and (z_nf is None or z_nf < 1.95), (i_f, i_nf))

# 3. alignment: an object only on the RIGHT of the frame must not be read from the left
d = np.full((DH, DW), 6.0, np.float32)
x1, y1 = to_d(1000, 300)
x2, y2 = to_d(1200, 600)
d[y1:y2, x1:x2] = 1.5
z_r, _ = de.object_depth(d, (1000, 300, 1200, 600), W, H)
z_l, _ = de.object_depth(d, (80, 300, 280, 600), W, H)
check(f"3 frame->depth mapping: right object {z_r} m (want 1.5), same box on the left {z_l} m (want 6.0)",
      z_r is not None and abs(z_r - 1.5) < 0.05 and z_l is not None and abs(z_l - 6.0) < 0.05, (z_r, z_l))

# 4. invalid pixels / tiny boxes -> unknown, not a number
d = np.full((DH, DW), np.nan, np.float32)
z_n, i_n = de.object_depth(d, (500, 300, 760, 640), W, H)
z_t, i_t = de.object_depth(np.full((DH, DW), 2.0, np.float32), (600, 400, 606, 404), W, H)
check(f"4 no valid depth -> {z_n} ({i_n['why']}); tiny box -> {z_t} ({i_t['why']})", z_n is None and z_t is None)


# 5. DistanceTracker: unknown unless fresh, camera still, and stable
class F:
    def __init__(self, seq, t):
        self.seq, self.t_cap = seq, t


dt = de.DistanceTracker(max_age_s=0.6, max_shift_px=40, need=3, max_ratio=1.25)
T = 100.0
for k, z in enumerate([2.0, 2.1, 1.95]):
    dt.observe(7, F(k + 1, T + 0.2 * k), z)
ok_v = dt.estimate(7, T + 0.5, F(3, T + 0.4), 5)
stale = dt.estimate(7, T + 1.2, F(3, T + 0.4), 5)
moving = dt.estimate(7, T + 0.5, F(3, T + 0.4), 90)
failed = dt.estimate(7, T + 0.5, F(3, T + 0.4), 5, status="failed")
dt.observe(8, F(1, T), 2.0)
dt.observe(8, F(2, T + 0.2), 3.2)
dt.observe(8, F(3, T + 0.4), 2.0)
unstable = dt.estimate(8, T + 0.5, F(3, T + 0.4), 5)
dt.observe(9, F(1, T), 2.0)
warm = dt.estimate(9, T + 0.1, F(1, T), 0)
dt.observe(10, F(1, T), 2.0)
dt.observe(10, F(1, T), 9.0)                           # same depth frame twice: counted once
check(f"5 stable {ok_v}; stale {stale}; moving {moving}; depth failed {failed}; unstable {unstable}; "
      f"first sample {warm}", ok_v[0] is not None and abs(ok_v[0] - 2.0) < 0.06 and stale[0] is None
      and moving[0] is None and failed[0] is None and unstable[0] is None and warm[0] is None
      and len(dt.hist[10]) == 1)


# 6. DepthWorker: latest-frame only, never a backlog
class SlowEngine:
    in_w, in_h = DW, DH

    def __init__(self, delay=0.15, out=2.0):
        self.delay, self.out, self.calls = delay, out, 0

    def infer(self, chw):
        self.calls += 1
        time.sleep(self.delay)
        return np.full((1, DH, DW), self.out, np.float32)


logs = []
eng = SlowEngine()
w = de.DepthWorker(lambda: eng, hz=100.0, log=logs.append)
t_end = time.monotonic() + 3.0
while w.status == "loading" and time.monotonic() < t_end:
    time.sleep(0.01)
small = np.zeros((DH, DW, 3), np.uint8)
last_cap = None
t0 = time.monotonic()
n_frames = 0
while time.monotonic() - t0 < 1.5:                    # a 30 fps camera for 1.5 s, submitting whenever allowed
    now = time.monotonic()
    if w.wants(now):
        w.submit(small, now, (0.0, 0.0))
        last_cap = now
    n_frames += 1
    time.sleep(1 / 30)
time.sleep(0.4)
lat = w.latest()
check(f"6 slow engine (150 ms) vs {n_frames} camera frames in 1.5 s: {w.n_done} inferences, {w.n_replaced} "
      f"replaced, newest depth is from the newest submitted frame ({lat is not None and lat.t_cap == last_cap})",
      w.n_done <= 12 and lat is not None and lat.t_cap == last_cap and w.n_done + w.n_replaced == w.n_submit)
w.close()

# 7. failures never raise into the caller and leave the status honest
def bad_load():
    raise SystemExit("Failed to load TensorRT engine x")  # what TRTDetector does


w2 = de.DepthWorker(bad_load, log=logs.append)
w2.thread.join(2)
check(f"7a engine load failure -> status {w2.status} ({w2.why}); wants() {w2.wants(time.monotonic())}",
      w2.status == "failed" and not w2.wants(time.monotonic()))


class Boom(SlowEngine):
    def infer(self, chw):
        raise SystemExit("TensorRT execute failed")


w3 = de.DepthWorker(lambda: Boom(), log=logs.append)
time.sleep(0.2)
w3.submit(small, time.monotonic(), (0, 0))
w3.thread.join(2)
check(f"7b inference failure -> status {w3.status}; latest {w3.latest()}", w3.status == "failed" and w3.latest() is None)


class Hang(SlowEngine):
    def infer(self, chw):
        time.sleep(5)
        return np.full((1, DH, DW), 2.0, np.float32)


w4 = de.DepthWorker(lambda: Hang(), stall_s=0.5, log=logs.append)
time.sleep(0.2)
w4.submit(small, time.monotonic(), (0, 0))
time.sleep(0.8)
check(f"7c a hung inference -> status {w4.health(time.monotonic())} (distances unknown, caller not blocked)",
      w4.status == "stalled")
w4.close()

w5 = de.DepthWorker(lambda: SlowEngine(delay=0.01, out=float("nan")), log=logs.append)
time.sleep(0.2)
w5.submit(small, time.monotonic(), (0, 0))
time.sleep(0.3)
check(f"7d all-NaN output -> not used (bad {w5.n_bad}, latest {w5.latest()})", w5.n_bad == 1 and w5.latest() is None)
w5.close()

# 8. camera-shift compensation: the box from a later frame is moved back to where the object was
d = np.full((DH, DW), 6.0, np.float32)
x1, y1 = to_d(400, 300)
x2, y2 = to_d(600, 600)
d[y1:y2, x1:x2] = 1.8
later_box = (430, 300, 630, 600)                       # camera turned: content moved +30 px since the depth frame
z_c, _ = de.object_depth(d, de.shift_box(later_box, 30, 0), W, H)
check(f"8 box shifted back by the camera motion since capture: {z_c} m (want 1.8)", z_c is not None and abs(z_c - 1.8) < 0.05)

# 9. regression (live run 2026-11-14 01:12): a track missing ONE frame must keep its distance history. The demo
#    calls forget_missing() with every track the tracker still holds (missed or not), not only the detected ones.
import re as _re
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "detect_demo.py"), encoding="utf-8").read()
blk = src[src.index("            live = set()"):src.index("            dist.forget_missing(live)")]
ok_order = blk.index("live.add(t.id)") < blk.index("if t.missed:")
dt9 = de.DistanceTracker(need=3)
for k in range(3):
    dt9.observe(5, F(k + 1, T + 0.25 * k), 3.9)
    dt9.forget_missing({5})                            # the track is still held by the tracker (maybe missed)
check(f"9 one-frame misses keep the history: demo adds the id before skipping missed tracks ({ok_order}); "
      f"estimate {dt9.estimate(5, T + 0.6, F(3, T + 0.5), 0)}", ok_order and dt9.estimate(5, T + 0.6, F(3, T + 0.5), 0)[0] == 3.9)

print("ALL PASSED" if not fails else f"{fails} FAILED")
_buildroot.finish(fails)
