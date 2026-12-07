#!/usr/bin/env python3
"""rc_v90 replay: --sync = deterministic offline mode (each depth map's proposals are waited for before the next frame;
the depth worker already finishes each map before the next frame offline). For A/B comparisons; --realtime stays
for timing / staleness measurements."""
import os
import sys

p = os.path.expanduser("~/safestep/rc_v90/tests/depth_replay.py")
s = open(p).read()
a = '''ap.add_argument("--snap", action="store_true", help="save an annotated frame for every shadow decision")'''
assert s.count(a) == 1
s = s.replace(a, a + '''
ap.add_argument("--sync", action="store_true", help="deterministic offline A/B mode: wait for each map's proposals")''')
b = '''            propw.offer(df, fs.lab, (cum_x, cum_y),'''
assert s.count(b) == 1
i = s.index(b)
j = s.index("\n", s.index("for t in flt.tracker.tracks if t.missed == 0])", i)) + 1
s = s[:j] + '''            if args.sync and not args.realtime:
                t_w = time.monotonic()
                while (propw.latest() is None or propw.latest()["seq"] != df.seq) and propw.failed is None \\
                        and time.monotonic() - t_w < 5.0:
                    time.sleep(0.002)
''' + s[j:]
open(p, "w").write(s)
print("patched", p)
