#!/usr/bin/env python3
"""v9.1: movement suggestions ("move left") - DISABLED BY DESIGN until distance accuracy is validated.

A direction may only be suggested when current perception shows a passable route with adequate BODY CLEARANCE:
  1. floor visible (floor model) along the whole candidate lane, from the wearer to beyond the obstruction;
  2. no proposal / tracked obstruction / unknown region inside that lane;
  3. lane width >= body width + margin, IN METRES.
Condition 3 needs metric depth; the depth model failed the tape check (relative ranking only), so clearance cannot be
measured. Unknown or unseen space is never treated as clear. Until a validated scale exists, suggest() returns
(None, reason) and SafeStep only says WHERE the obstruction is and asks the wearer to pause."""

CLEARANCE_VALIDATED = False      # set True only after a documented distance-accuracy check passes


def suggest(obstructions, floor_mask=None, scale_m_per_px=None):
    """-> (direction or None, reason). Never guesses: any missing input means no suggestion."""
    if not CLEARANCE_VALIDATED or scale_m_per_px is None:
        return None, "body clearance cannot be measured (distance accuracy not validated): ask the wearer to pause"
    if floor_mask is None:
        return None, "floor not visible: unknown space is not clear space"
    return None, "lane assessment not implemented beyond the safety gate"


# --- v9.17 DEMO guidance (--guide, OFF by default; NOT VALIDATED) ------------------------------------------------
# Owner's order of 2026-11-25 for the capstone demonstration: say "move left" / "move right" when one side looks
# open. This does NOT lift the gate above: suggest() and CLEARANCE_VALIDATED are unchanged, and nothing here measures
# body clearance. It is an IMAGE rule: a side is offered only when the floor model sees floor along that side of the
# picture, no tracked object stands in it and the close-range sensor on that side reads nothing. Unknown floor counts
# as NOT open. When neither side passes, the warning keeps "Please pause.".
FLOOR_LABEL = 1                                  # floor_obstacles.FLOOR
LANES = {"left": (0.04, 0.36), "right": (0.64, 0.96)}   # image columns (fractions of the width) beside the route
MIN_FLOOR = 0.75                                 # share of the lane that must be labelled floor
MIN_BOX_SHARE = 0.20                             # a tracked object covering this share of the lane width blocks it
TIE = 0.05


def lane_report(lab, frame_w, frame_h, base_y, boxes=(), near=()):
    """How open each side looks. lab: floor-label map (rows x cols) or None; base_y: image row of the obstruction's
    base; boxes: (x1, y1, x2, y2) of every tracked object in view; near: labels of close-range sensors reading
    something ('left', 'right', ...). -> {'left': {'floor': share or None, 'blocked': reason or '', 'free': bool},
    'right': {...}}. Never raises."""
    out = {}
    try:                                             # from beside the obstruction down to the user
        y0 = min(max(0.45 * frame_h, float(base_y) - 0.12 * frame_h), 0.85 * frame_h)
    except (TypeError, ValueError):
        return {s_: {"floor": None, "blocked": "not assessed (bad input)", "free": False} for s_ in LANES}
    for side, (a, b) in LANES.items():
        floor, blocked = None, ""
        try:
            if lab is None:
                blocked = "no floor model"
            else:
                rows, cols = lab.shape[:2]
                r0 = min(rows - 1, max(0, int(round(y0 / frame_h * rows))))
                c0, c1 = int(round(a * cols)), max(int(round(a * cols)) + 1, int(round(b * cols)))
                cell = lab[r0:, c0:c1]
                floor = float((cell == FLOOR_LABEL).mean()) if cell.size else 0.0
                if floor < MIN_FLOOR:
                    blocked = f"floor seen on {floor:.0%} of this side (< {MIN_FLOOR:.0%})"
            x0, x1 = a * frame_w, b * frame_w
            for bx in boxes or ():
                if bx[3] < y0:                        # its base is farther away than the obstruction: not in the lane
                    continue
                share = max(0.0, min(bx[2], x1) - max(bx[0], x0)) / max(1.0, x1 - x0)
                if share >= MIN_BOX_SHARE and not blocked:
                    blocked = f"an object covers {share:.0%} of this side"
            if side in set(near or ()) and not blocked:
                blocked = "the close-range sensor on this side reads something"
        except Exception as e:  # noqa: BLE001      a broken input must never stop a warning
            floor, blocked = None, f"not assessed ({e.__class__.__name__})"
        out[side] = {"floor": None if floor is None else round(floor, 2), "blocked": blocked, "free": not blocked}
    return out


def choose_side(where, report):
    """'left' / 'right' / None for an obstruction that is 'ahead', on the 'left' or on the 'right'.
    Left -> only right may be offered; right -> only left; ahead -> the open side with more floor (right on a tie)."""
    try:
        free = {s: r for s, r in (report or {}).items() if r.get("free")}
        if where == "left":
            return "right" if "right" in free else None
        if where == "right":
            return "left" if "left" in free else None
        if where != "ahead" or not free:
            return None
        if len(free) == 1:
            return next(iter(free))
        fl, fr = free["left"].get("floor") or 0.0, free["right"].get("floor") or 0.0
        return "left" if fl > fr + TIE else "right"
    except Exception:  # noqa: BLE001
        return None
