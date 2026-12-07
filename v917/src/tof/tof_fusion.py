#!/usr/bin/env python3
"""SafeStep v7.6 DEV: camera <-> forward-ToF (VL53L5CX 8x8) scaffolding. LOGGING ONLY - never used for speech or
warning decisions. NOT HARDWARE-VERIFIED: the geometry below is ASSUMED (datasheet field of view, no mounting
calibration). Every result says so.

What it does
- zone_center_px(): where each ToF zone's centre ray lands in the camera image (pinhole model, both fields of view,
  plus mounting yaw/pitch offsets and a 0/90/180/270 deg rotation, all from a calibration dict).
- distance_for_box(): the nearest VALID distance among zones whose centre falls inside a camera box. Zones that are
  not valid stay UNKNOWN; if none is valid the answer is None ("unknown"), never "clear" and never "far".
- pick_frame(): the ToF frame closest in time to a camera frame (both on the Jetson monotonic clock), only within a
  tolerance; otherwise None.
"""
import math

from tof_receiver import zone_scene_rc

# ASSUMED, UNVERIFIED: VL53L5CX datasheet FoV 45 x 45 deg (63 deg diagonal); the Lenovo FHD webcam's FoV is not
# documented here - 70 x 43 deg is a placeholder for a 16:9 webcam. Mounting offsets 0 = sensor exactly aligned.
DEFAULT_CALIB = {"tof_hfov": 45.0, "tof_vfov": 45.0, "cam_hfov": 70.0, "cam_vfov": 43.0,
                 "yaw_deg": 0.0, "pitch_deg": 0.0, "rot90": 0, "verified": False,
                 "note": "assumed geometry: bench calibration needed before any use"}


def zone_angles(i, calib=DEFAULT_CALIB):
    """Zone index -> (azimuth deg, elevation deg) of its centre ray, relative to the camera axis."""
    r, c = zone_scene_rc(i)                        # row from top, column from left as seen in the scene
    for _ in range(int(calib.get("rot90", 0)) % 4):  # sensor mounted rotated by 90 deg steps
        r, c = c, 7 - r
    az = ((c + 0.5) / 8.0 - 0.5) * calib["tof_hfov"] + calib["yaw_deg"]
    el = (0.5 - (r + 0.5) / 8.0) * calib["tof_vfov"] + calib["pitch_deg"]
    return az, el


def zone_center_px(i, w, h, calib=DEFAULT_CALIB):
    az, el = zone_angles(i, calib)
    fx = (w / 2.0) / math.tan(math.radians(calib["cam_hfov"] / 2.0))
    fy = (h / 2.0) / math.tan(math.radians(calib["cam_vfov"] / 2.0))
    return w / 2.0 + fx * math.tan(math.radians(az)), h / 2.0 - fy * math.tan(math.radians(el))


def zones_in_box(box, w, h, calib=DEFAULT_CALIB):
    x1, y1, x2, y2 = box
    out = []
    for i in range(64):
        x, y = zone_center_px(i, w, h, calib)
        if x1 <= x <= x2 and y1 <= y <= y2:
            out.append(i)
    return out


def distance_for_box(frame, box, w, h, calib=DEFAULT_CALIB):
    """-> dict(min_mm=None|int, valid=n, unknown=m, zones=k, verified=bool, why=str). min_mm None = UNKNOWN."""
    idx = zones_in_box(box, w, h, calib)
    if frame is None:
        return {"min_mm": None, "valid": 0, "unknown": len(idx), "zones": len(idx), "verified": calib["verified"],
                "why": "no fresh ToF frame"}
    vals = [frame["zones"][i]["mm"] for i in idx]
    valid = [v for v in vals if v is not None]
    why = ("no ToF zone inside this box" if not idx else
           "all zones inside the box are UNKNOWN" if not valid else "nearest valid zone inside the box")
    return {"min_mm": min(valid) if valid else None, "valid": len(valid), "unknown": len(vals) - len(valid),
            "zones": len(idx), "verified": calib["verified"], "why": why}


def pick_frame(frames, cam_mono, max_dt=0.10):
    """frames: ToF frames with 't_ready_mono' (Jetson clock, may be None if the clock is not mapped yet).
    Returns the one closest to cam_mono within max_dt seconds, else None (never a guess from an old frame)."""
    best, best_dt = None, max_dt
    for fr in frames:
        t = fr.get("t_ready_mono")
        if t is None:
            continue
        dt = abs(t - cam_mono)
        if dt <= best_dt:
            best, best_dt = fr, dt
    return best


def describe(res):
    """One log string; always says that the geometry is unverified until calibrated."""
    tag = "" if res["verified"] else " [ASSUMED geometry, unverified]"
    if res["min_mm"] is None:
        return f"ToF: unknown ({res['why']}; {res['zones']} zones){tag}"
    return f"ToF: nearest valid {res['min_mm']} mm ({res['valid']}/{res['zones']} zones valid){tag}"
