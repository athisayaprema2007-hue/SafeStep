#!/usr/bin/env python3
"""Score the v7.7 depth ESTIMATES against TAPE-MEASURED distances (the physical check, see DEPTH_V77.md).

placements file (one per line, '#' comments):  SET  START_HH:MM:SS  END_HH:MM:SS  TRUE_M  TILT  NOTE
  SET  = calib | eval   (calibration placements may be used to derive a correction; eval placements NEVER are)
  TRUE_M = horizontal distance, camera lens -> nearest face of the object, object centred in view (metres)
  TILT = level | down15 | ... (camera angle for that placement)
usage: distance_check.py PLACEMENTS DEPTH_LOG.jsonl [--any-position | --person]
  --person: the test object is a person standing centred (middle 40 % of the frame); all their track ids count.
  --any-position: use a new object centred in the middle 40 % of the frame even if the walking-path rule says it is
  not in the path (e.g. its base is cut off by the bottom of the picture). People are never scored.

Order of the report (owner's rule, 2026-11-14):
  1. RAW errors for every placement, and the raw EVAL result against the bar. Nothing corrected.
  2. A scale correction is derived from CALIB placements only, and only if the calibration SUPPORTS it:
     >= 2 calib placements, each shown >= 80 % of its frames, and their true/estimate ratios agree
     (max/min <= 1.10, i.e. one factor explains them). Otherwise: "no correction".
  3. Only if supported: the corrected EVAL result, against the same bar. EVAL placements never feed the factor.
Bar (proposed, owner decides): every EVAL placement shown >= 80 % and |error| <= max(15 % of true, 0.30 m),
checked per tilt. The script decides nothing: distance speech stays off until the owner says otherwise."""
import collections
import json
import statistics as st
import sys

PERSON = "--person" in sys.argv   # the test object is a person standing centred (any track id)
ANY_POS = "--any-position" in sys.argv   # count a centred new object even if the path rule says "out"
SHOWN_MIN, RATIO_SPREAD_MAX, REL_TOL, ABS_TOL = 0.80, 1.10, 0.15, 0.30


def load(pl, log):
    places = []
    for line in open(pl):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        f = line.split(None, 5)
        places.append({"set": f[0], "a": f[1], "b": f[2], "true": float(f[3]), "tilt": f[4],
                       "note": f[5] if len(f) > 5 else ""})
    rows = [json.loads(x) for x in open(log) if x.strip()]
    return places, rows


def secs(hms):
    h, m, s = hms[:8].split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)


def score(places, rows):
    """The scored object is the in-path track that FIRST APPEARED during the placement (from 10 s before the window
    start, i.e. when the box was put down), so furniture that was in view before (bed, TV stand) is never scored.
    If no new track exists, the most common in-path track is used and flagged FURNITURE? - check before trusting."""
    first = {}
    for r in rows:
        first.setdefault(r["id"], secs(r["wall"]))
    out = []
    for p in places:
        win = [r for r in rows if p["a"] <= r["wall"][:8] <= p["b"] and r["label"] != "person"
               and (r.get("in") if not ANY_POS else 0.30 * 1280 <= (r["box"][0] + r["box"][2]) / 2 <= 0.70 * 1280)]
        res = dict(p=p, est=None, n_s=0, n=0, why=collections.Counter(), label="-", tid=None, flag="")
        if PERSON:
            win = [r for r in rows if p["a"] <= r["wall"][:8] <= p["b"] and r["label"] == "person"
                   and 0.30 * 1280 <= (r["box"][0] + r["box"][2]) / 2 <= 0.70 * 1280]
            shown = [r["z_shown_m"] for r in win if r.get("z_shown_m") is not None]
            res.update(est=st.median(shown) if shown else None, n_s=len(shown), n=len(win), label="person",
                       tid=",".join(sorted({str(r["id"]) for r in win})) or None,
                       why=collections.Counter(r["why"].split(" (")[0] for r in win if r.get("z_shown_m") is None))
            res["share"] = res["n_s"] / res["n"] if res["n"] else 0.0
            out.append(res)
            continue
        if win:
            new = [r for r in win if first[r["id"]] >= secs(p["a"]) - 10]
            if new:
                tid = collections.Counter(r["id"] for r in new).most_common(1)[0][0]
            else:
                tid = collections.Counter(r["id"] for r in win).most_common(1)[0][0]
                res["flag"] = "FURNITURE? (no object appeared during this placement)"
            mine = [r for r in win if r["id"] == tid]
            shown = [r["z_shown_m"] for r in mine if r.get("z_shown_m") is not None]
            res.update(est=st.median(shown) if shown else None, n_s=len(shown), n=len(mine), tid=tid,
                       label=mine[0]["label"],
                       why=collections.Counter(r["why"].split(" (")[0] for r in mine if r.get("z_shown_m") is None))
        res["share"] = res["n_s"] / res["n"] if res["n"] else 0.0
        out.append(res)
    return out


def tol(true):
    return max(REL_TOL * true, ABS_TOL)


def judge(out, k, title):
    """EVAL placements against the bar, per tilt. k = scale factor (1.0 = raw)."""
    ev = [o for o in out if o["p"]["set"] == "eval"]
    print(f"\n{title}")
    if not ev:
        print("  no EVAL placements")
        return None
    ok_all = True
    for tilt in sorted({o["p"]["tilt"] for o in ev}):
        sub = [o for o in ev if o["p"]["tilt"] == tilt]
        for o in sub:
            p = o["p"]
            if o["est"] is None:
                print(f"  {tilt:7} {p['true']:4.2f} m: NO estimate (shown {o['n_s']}/{o['n']}) -> FAIL")
                ok_all = False
                continue
            e = o["est"] * k
            err = e - p["true"]
            ok = abs(err) <= tol(p["true"]) and o["share"] >= SHOWN_MIN and not o["flag"]
            ok_all &= ok
            print(f"  {tilt:7} {p['true']:4.2f} m: est {e:5.2f} m, error {err:+.2f} m ({err / p['true']:+.0%}), "
                  f"allowed +/-{tol(p['true']):.2f} m, shown {o['share']:.0%} -> {'pass' if ok else 'FAIL'}")
        rel = [abs(o["est"] * k - o["p"]["true"]) / o["p"]["true"] for o in sub if o["est"] is not None]
        if rel:
            print(f"  {tilt:7} relative error median {st.median(rel):.0%}, max {max(rel):.0%}")
    print(f"  => {'MEETS' if ok_all else 'does NOT meet'} the proposed bar")
    return ok_all


def main():
    places, rows = load(sys.argv[1], sys.argv[2])
    out = score(places, rows)
    print("1. RAW (uncorrected) per placement")
    print(f"{'set':5} {'tilt':7} {'true':>5} {'est':>6} {'err':>7} {'rel':>5} {'shown':>11}  object / unknown reasons")
    for o in out:
        p = o["p"]
        if o["est"] is None:
            print(f"{p['set']:5} {p['tilt']:7} {p['true']:5.2f}   none                {o['n_s']}/{o['n']}  "
                  f"no estimate {dict(o['why'])} {p['note']}")
            continue
        err = o["est"] - p["true"]
        print(f"{p['set']:5} {p['tilt']:7} {p['true']:5.2f} {o['est']:6.2f} {err:+6.2f}m {err / p['true']:+5.0%} "
              f"{o['n_s']:4}/{o['n']:<4}{o['share']:4.0%}  #{o['tid']} {o['label']} "
              f"{dict(o['why']) if o['why'] else ''} {o['flag']} {p['note']}")
    raw_ok = judge(out, 1.0, "1b. RAW EVAL result (no correction)")

    cal = [o for o in out if o["p"]["set"] == "calib"]
    usable = [o for o in cal if o["est"] is not None and o["share"] >= SHOWN_MIN and not o["flag"]]
    ratios = [o["p"]["true"] / o["est"] for o in usable]
    print("\n2. Calibration (CALIB placements only)")
    for o in cal:
        r = "-" if o["est"] is None else f"{o['p']['true'] / o['est']:.3f}"
        print(f"  {o['p']['tilt']:7} {o['p']['true']:4.2f} m: true/est {r}, shown {o['share']:.0%}"
              f"{'' if o in usable else '  (not usable: shown < 80 % or no estimate)'}")
    why_not = None
    if len(cal) < 2:
        why_not = f"only {len(cal)} calib placement(s); need >= 2"
    elif len(usable) < len(cal):
        why_not = f"{len(cal) - len(usable)} calib placement(s) shown < 80 % or without an estimate"
    elif max(ratios) / min(ratios) > RATIO_SPREAD_MAX:
        why_not = (f"ratios disagree (max/min {max(ratios) / min(ratios):.2f} > {RATIO_SPREAD_MAX}): "
                   "a single scale factor does not explain the calibration")
    if why_not:
        print(f"  => NO correction: {why_not}. Use the RAW result above.")
        k = None
    else:
        k = st.median(ratios)
        print(f"  => calibration supports one scale factor: k = {k:.3f} (ratio spread "
              f"{max(ratios) / min(ratios):.2f}). NOT applied anywhere automatically.")
        cor_ok = judge(out, k, f"3. CORRECTED EVAL result (estimate x {k:.3f}; EVAL never used for k)")
    print("\nSUMMARY: raw " + ("meets" if raw_ok else "does not meet") + " the bar; "
          + ("no correction (calibration does not support one)" if k is None else
             f"correction k={k:.3f} " + ("meets" if cor_ok else "does not meet") + " the bar on the held-out positions")
          + ". Distance speech stays OFF until the owner decides.")


if __name__ == "__main__":
    main()
