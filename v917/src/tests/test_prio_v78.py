#!/usr/bin/env python3
"""v7.8 DEV prio_shadow tests (synthetic depth, fake tracks; no camera/GPU). Rules only, not real-world accuracy."""
import _buildroot  # v9.2 F7: provenance + exit status
import json
import os
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import depth_est as de  # noqa: E402
import prio_shadow as ps  # noqa: E402

W, H, DW, DH = 1280, 720, 518, 294
fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{info}]"), flush=True)
    fails += 0 if cond else 1


class T:
    def __init__(self, tid, box, cls=0):
        self.id, self.box, self.cls = tid, box, cls


def dmap(objs, bg=6.0):
    d = np.full((DH, DW), bg, np.float32)
    for (x1, y1, x2, y2), z in objs:
        d[int(y1 * DH / H):int(y2 * DH / H), int(x1 * DW / W):int(x2 * DW / W)] = z
    return d


class FakeDepth:
    def __init__(self, d, t_cap=10.0, shift=(0.0, 0.0), status="ok"):
        self.df = de.DepthFrame(d, t_cap, t_cap + 0.05, 50.0, shift, 1, 1.0)
        self.status = status

    def health(self, now):
        return self.status

    def latest(self):
        return self.df


A, B = (400, 300, 560, 600), (700, 300, 860, 600)
cov = lambda c: 0.5  # noqa: E731
log = os.path.join(tempfile.mkdtemp(), "prio.jsonl")


def run(depth, cands, default, now=10.2, cum=(0.0, 0.0), apply=False, band=0.15):
    p = ps.PrioShadow(depth, W, H, log_path=log, band=band, apply=apply)
    p.set_frame(now, cum[0], cum[1], None)
    r = p.choose(cands, default, cov, now)
    p.log.close()
    last = [json.loads(x) for x in open(log)]
    return r, (last[-1] if last else None), p


ta, tb = T(1, A), T(2, B)
# 1 B clearly nearer than the existing choice A: proposal B, but SHADOW returns None (existing choice kept)
r, rec, _ = run(FakeDepth(dmap([(A, 3.0), (B, 1.5)])), [ta, tb], ta)
check(f"1 nearer candidate proposed in the log, shadow keeps the existing choice ({rec['reason']})",
      r is None and rec["proposed"] == 2 and rec["existing"] == 1 and rec["differs"] and not rec["applied"])
# 2 apply mode (replays only) returns the nearer one
r, rec, _ = run(FakeDepth(dmap([(A, 3.0), (B, 1.5)])), [ta, tb], ta, apply=True)
check("2 apply mode (replay only) announces the nearer candidate", r is tb and rec["applied"])
# 3 within the band -> existing
r, rec, _ = run(FakeDepth(dmap([(A, 2.2), (B, 2.0)])), [ta, tb], ta, apply=True)
check(f"3 10 % apart, band 15 % -> existing choice ({rec['reason']})", r is ta and not rec["differs"])
# 4 one candidate without depth (box over NaN) -> existing
d = dmap([(A, 3.0)])
d[int(300 * DH / H):int(600 * DH / H), int(700 * DW / W):int(860 * DW / W)] = np.nan
r, rec, _ = run(FakeDepth(d), [ta, tb], ta, apply=True)
check(f"4 unknown depth for one candidate -> existing ({rec['reason']})", r is ta and rec["reason"].startswith("unknown"))
# 5 stale depth (0.9 s old) -> existing
r, rec, _ = run(FakeDepth(dmap([(A, 3.0), (B, 1.5)]), t_cap=9.3), [ta, tb], ta, apply=True)
check(f"5 stale depth -> existing ({rec['reason']})", r is ta and "stale" in rec["reason"])
# 6 camera moved 60 px since the depth frame -> existing
r, rec, _ = run(FakeDepth(dmap([(A, 3.0), (B, 1.5)])), [ta, tb], ta, cum=(60.0, 0.0), apply=True)
check(f"6 camera moved -> existing ({rec['reason']})", r is ta and "camera moved" in rec["reason"])
# 7 depth failed / stalled -> existing
r, rec, _ = run(FakeDepth(dmap([(A, 3.0), (B, 1.5)]), status="stalled"), [ta, tb], ta, apply=True)
check(f"7 depth stalled -> existing ({rec['reason']})", r is ta and "stalled" in rec["reason"])
# 8 single candidate -> no decision, nothing logged
open(log, "w").close()
r, rec, p = run(FakeDepth(dmap([(A, 3.0)])), [ta], ta, apply=True)
check("8 single candidate -> untouched, not logged", r is None and rec is None and p.n_multi == 0)


# 9 an exception inside never propagates (warnings safe)
class Broken(FakeDepth):
    def latest(self):
        raise RuntimeError("boom")


r, rec, p = run(Broken(dmap([])), [ta, tb], ta, apply=True)
check("9 internal error -> None (existing choice), counted", r is None and p.n_errors == 1)
# 10 camera-shift compensation: content moved +30 px since the depth frame; the nearer object is found where it was
d = dmap([((370, 300, 530, 600), 3.0), ((670, 300, 830, 600), 1.5)])
r, rec, _ = run(FakeDepth(d), [ta, tb], ta, cum=(30.0, 0.0), apply=True)
check("10 boxes shifted back by camera motion before sampling", r is tb, rec)
# 11 follow-up: after a contested choice, each NEW depth map re-ranks the same objects (logging only)
fd = FakeDepth(dmap([(A, 3.0), (B, 1.5)]))
p = ps.PrioShadow(fd, W, H, log_path=log, band=0.15)
p.set_frame(10.2, 0.0, 0.0, None)
p.choose([ta, tb], ta, cov, 10.2)
p.set_frame(10.3, 0.0, 0.0, None)                       # same depth map -> nothing new
fd.df = de.DepthFrame(dmap([(A, 3.1), (B, 1.4)]), 10.35, 10.4, 50.0, (0.0, 0.0), 2, 1.0)
p.set_frame(10.45, 0.0, 0.0, None)                      # new map -> one follow-up line
fd.df = de.DepthFrame(dmap([(A, 3.1), (B, 1.4)]), 12.0, 12.05, 50.0, (0.0, 0.0), 3, 1.0)
p.set_frame(12.1, 0.0, 0.0, None)                       # after 1.5 s -> no more follow-ups
p.log.close()
fu = [json.loads(x) for x in open(log) if '"followup"' in x]
check(f"11 follow-up re-ranking: {len(fu)} line(s), order {fu[0]['order_near_to_far'] if fu else None}",
      len(fu) == 1 and fu[0]["order_near_to_far"] == [2, 1] and p.n_errors == 0)
print("ALL PASSED" if not fails else f"{fails} FAILED")
_buildroot.finish(fails)
