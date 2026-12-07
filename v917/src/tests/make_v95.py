#!/usr/bin/env python3
"""Build dev_v95 from dev_v94 (read only): the two findings of the independent review of v9.4 (2026-11-15).
No feature, no detection threshold, no change to when a warning is decided. Area suppression stays OFF; new-layer
speech stays opt-in. Rebuildable: the edited files are copied from dev_v94 again on every run.

A attempts   every speech request of the hazard layer has its OWN attempt number. It is in the decision, travels with
             the Speaker's report (hz.ack(track, status, attempt)) and keys the delivery state and the timeout. A
             report settles only its own attempt: a late report of an earlier warning can no longer settle, or
             restore the state of, a newer (urgent) one. An urgent decision still interrupts: nothing is postponed.
             A failed earlier attempt hands its own 'restore to' state on to the attempt that superseded it, so two
             failures in either order leave the hazard NOT warned.
G coverage   a piece marked 'covered by a region warned just before' records WHICH attempt's region covered it, if
             that attempt is still undelivered. When that attempt fails, the coverage is taken back: on live
             identities, on identities in the revival cache, and in every 'restore to' copy (track and pending
             attempt). A delivered source leaves the coverage standing (no duplicate)."""
import os
import shutil

D = os.path.expanduser("~/safestep/dev_v95")
SRC = os.path.expanduser("~/safestep/dev_v94")
OWN, PREV = os.path.basename(D), os.path.basename(SRC)

if not os.path.isdir(D):
    def _skip(d, names):
        if os.path.realpath(d) == os.path.realpath(os.path.join(SRC, "logs")):
            return names                                    # the previous build's run logs are not this build's
        return [n for n in names if n == "__pycache__" or n.endswith(".pyc")]
    shutil.copytree(SRC, D, symlinks=True, ignore=_skip)
for _f in ("detect_demo.py", "hazard_layer.py", "start.sh", os.path.join("tests", "run_tests.sh"),
           os.path.join("historical", "README.txt")):
    shutil.copy2(os.path.join(SRC, _f), os.path.join(D, _f))
os.makedirs(os.path.join(D, "historical", "docs"), exist_ok=True)
for _f in ("README_V94_REVIEW.md", "SHA256SUMS_v94.txt"):   # the previous build's documents: set aside
    if os.path.exists(os.path.join(D, _f)):
        shutil.move(os.path.join(D, _f), os.path.join(D, "historical", "docs", _f))


def edit(path, old, new, count=1):
    p = os.path.join(D, path)
    s = open(p).read()
    n = s.count(old)
    assert n == count, f"{path}: anchor found {n} times, expected {count}:\n{old[:160]}"
    open(p, "w").write(s.replace(old, new))


def cut(path, start, end, new):
    """Replace everything from `start` up to and including `end` (start exactly once; end the first one after it)."""
    p = os.path.join(D, path)
    s = open(p).read()
    assert s.count(start) == 1 and s.count(end) >= 1, f"{path}: slice markers not unique: {start[:60]!r} / {end[:60]!r}"
    i = s.index(start)
    j = s.index(end, i) + len(end)
    open(p, "w").write(s[:i] + new + s[j:])


# =================================================================== names of the build (no behaviour)
edit("start.sh", "# SafeStep dev_v94 (NOT VALIDATED)", "# SafeStep dev_v95 (NOT VALIDATED)")
edit("start.sh", "L=$HOME/safestep/logs/v94_$(date", "L=$HOME/safestep/logs/v95_$(date")
edit(os.path.join("tests", "run_tests.sh"), "OUT=${2:-$HOME/safestep/checks/audit_v94/after}",
     "OUT=${2:-$HOME/safestep/checks/audit_v95/after}")
edit(os.path.join("historical", "README.txt"), "historical/ - NOT PART OF dev_v94", "historical/ - NOT PART OF dev_v95")
edit("detect_demo.py", 'VERSION_LABEL = ("SafeStep v9.4 DEV (v9.3 + entry points, bounded fallback, cache revocation;',
     'VERSION_LABEL = ("SafeStep v9.5 DEV (v9.4 + hazard-layer attempt numbers, region coverage tied to its delivery; '
     'entry points, bounded fallback, cache revocation;')

# =================================================================== A: the report carries the attempt
edit("detect_demo.py",
     '''                                    on_result=lambda st, pid=hd["ptrack"]: hz.ack(pid, st))       # v9.2 F5, F6''',
     '''                                    on_result=lambda st, pid=hd["ptrack"], aid=hd.get("attempt"):
                                    hz.ack(pid, st, aid))       # v9.2 F5, F6; v9.5 A: + the attempt number''')

edit("hazard_layer.py",
     '''        self.pending = {}                 # ptrack id -> what to restore if the warning is not delivered''',
     '''        self.pending = {}                 # ptrack id -> its LATEST unsettled attempt (same record as in attempts)
        self.attempts = {}                # v9.5 A: attempt number -> record of every speech request not yet settled
        self.say_seq = 0                  # v9.5 A: number of the last speech request of this layer''')

# the 'restore to' copies of an undelivered existing warning: every unsettled attempt, not only the latest per track
edit("hazard_layer.py", '''            for pend in self.pending.values():
                if pend.get("before_bid") == bid:''', '''            for pend in self.attempts.values():           # v9.5 A: every unsettled attempt
                if pend.get("before_bid") == bid:''')

cut("hazard_layer.py", '''    def ack(self, ptrack, status):''',
    '''                         "result": "NOT delivered: warned state restored, the hazard will be decided again"}, now)
''', '''    def ack(self, ptrack, status, attempt=None):
        """Speech thread: only hand the report over; it is applied on the main thread in the next update.
        v9.5 A: `attempt` is the number in the decision (d["attempt"]). The main loop always passes it. Without it
        (older callers) the report is matched by its content: 'started', 'failed:launch' and 'dropped' go to the
        track's oldest attempt that has not started, every other final report to its oldest started attempt. That
        is a best guess (a failed old-voice fallback also reports 'failed:launch'). A report that names an attempt
        is never applied to another one."""
        self.acks.append((ptrack, str(status), attempt))

    def _take_acks(self, now):
        for aid, rec in list(self.attempts.items()):    # v9.3 R1 / v9.5 A: bounded PER ATTEMPT
            if now - rec.get("started", rec["t"]) > self.pending_max_s:
                self.acks.append((rec["ptrack"], "failed:no-report", aid))
        while self.acks:
            item = self.acks.popleft()
            pid, status = item[0], item[1]
            aid = item[2] if len(item) > 2 else None
            if aid is not None:
                rec = self.attempts.get(aid)
                if rec is None or rec["ptrack"] != pid:
                    # already settled (or never this track's): it must not touch any other attempt
                    self._write({"kind": "delivery_report_ignored", "ptrack": pid, "attempt": aid, "status": status,
                                 "why": "that attempt is already settled or unknown"}, now)
                    continue
            else:
                # No number: the report can only be matched by what it says. A playback that has started cannot
                # then fail to launch or be dropped unplayed; one that has not started cannot complete or be cut.
                mine = sorted((r for r in self.attempts.values() if r["ptrack"] == pid), key=lambda r: r["attempt"])
                fresh_ = [r for r in mine if "started" not in r]
                if status == "started":
                    mine = fresh_
                elif status.startswith(("failed:launch", "dropped")):
                    mine = fresh_ or mine
                else:
                    mine = [r for r in mine if "started" in r] or mine
                if not mine:
                    continue
                rec = mine[0]
                aid = rec["attempt"]
            if status == "started":
                rec["started"] = now
                self._write({"kind": "delivery", "ptrack": pid, "attempt": aid, "status": status}, now)
                continue
            # v9.3 R2: playback completed, or cut BY the Speaker after its protected part ("cut:<played>:<needed>").
            # "failed:..." (player error, launch error, no report) is never delivered, whatever the elapsed time.
            part = status.split(":")
            delivered = status == "completed" or (part[0] == "cut" and len(part) >= 3 and float(part[2]) > 0
                                                  and float(part[1]) >= float(part[2]))
            del self.attempts[aid]
            if self.pending.get(pid) is rec:
                self.pending.pop(pid, None)
            if delivered:
                self.n["delivered"] = self.n.get("delivered", 0) + 1
                self._area_note(rec["box"], rec["z"], now)
                self._write({"kind": "delivery", "ptrack": pid, "attempt": aid, "status": status,
                             "result": "delivered"}, now)
                continue
            t = next((x for x in self.tracks if x.id == pid), None) or \\
                next((dd[0] for dd in self.dead if dd[0].id == pid), None)
            newer = sorted((r for r in self.attempts.values() if r["ptrack"] == pid and r["attempt"] > aid),
                           key=lambda r: r["attempt"])
            if newer and newer[0]["before"] == rec["state"]:
                # v9.5 A: a newer attempt for this hazard is in flight and would restore the state THIS attempt set.
                # This attempt was not delivered, so the newer one must restore what was there before it.
                newer[0]["before"], newer[0]["before_bid"] = rec["before"], rec["before_bid"]
                newer[0]["before_src"] = rec.get("before_src")
                how = "the newer attempt %d now restores to the state before this one" % newer[0]["attempt"]
            elif t is not None and t.warned == rec["state"]:
                t.warned = rec["before"]                    # not heard: the hazard is NOT warned
                how = "warned state restored, the hazard will be decided again"
            else:
                how = "the hazard's state was set by another attempt and is left to that attempt"
            if t is not None:
                if getattr(t, "warned_before", None) == rec["state"]:
                    t.warned_before = rec["before"]
                t.undelivered = getattr(t, "undelivered", 0) + 1
                t.retry_after = now + (10.0 if t.undelivered >= 3 else 0.0)
            if rec["region"] in self.warned_regions:
                self.warned_regions.remove(rec["region"])
            dep = self._uncover(aid)                        # v9.5 G
            self.n["undelivered"] = self.n.get("undelivered", 0) + 1
            self._write({"kind": "delivery", "ptrack": pid, "attempt": aid, "status": status,
                         "result": "NOT delivered: " + how, "coverage_taken_back_from": dep}, now)

    def _uncover(self, aid):
        """v9.5 G: attempt `aid` was not delivered. Every coverage that came from ITS region is taken back: on live
        identities, on identities in the revival cache, and in the copies that could restore it later.
        -> ids of the tracks that are no longer covered."""
        freed = []
        for t in list(self.tracks) + [dd[0] for dd in self.dead]:
            if getattr(t, "cover_src", None) == aid:
                t.cover_src = None
                if t.warned is not None and str(t.warned[2]).startswith("covered by a region"):
                    t.warned = None
                    freed.append(t.id)
            if getattr(t, "before_src", None) == aid:
                t.before_src = None
                b = getattr(t, "warned_before", None)
                if b is not None and str(b[2]).startswith("covered by a region"):
                    t.warned_before = None
        for r in self.attempts.values():
            if r.get("before_src") == aid:
                r["before"], r["before_src"] = None, None
                if r["ptrack"] not in freed:
                    freed.append(r["ptrack"])
        if freed:
            self.n["coverage_revoked"] = self.n.get("coverage_revoked", 0) + len(freed)
        return freed
''')

edit("hazard_layer.py", '''        t.before_bid = getattr(t, "cover_bid", None) if (before is not None and "baseline" in str(before[2])) else None
''', '''        t.before_bid = getattr(t, "cover_bid", None) if (before is not None and "baseline" in str(before[2])) else None
        # v9.5 G: ... or a coverage inherited from another attempt's region that is still undelivered
        t.before_src = (getattr(t, "cover_src", None)
                        if (before is not None and str(before[2]).startswith("covered by a region")) else None)
''')

edit("hazard_layer.py", '''            self.warned_regions.append(region)                                           # v9.1 H2
            self.pending[t.id] = {"before": before, "before_bid": t.before_bid, "t": now, "region": region, "box": list(d["box"]),
                                  "z": t.z_now()}
            d["delivery"] = "pending"
''', '''            self.say_seq += 1                               # v9.5 A: this request's own number
            region.append(self.say_seq)                     # v9.5 G: the region knows which attempt it came from
            self.warned_regions.append(region)                                           # v9.1 H2
            rec = {"attempt": self.say_seq, "ptrack": t.id, "kind": kind, "state": t.warned, "before": before,
                   "before_bid": t.before_bid, "before_src": t.before_src, "t": now, "region": region,
                   "box": list(d["box"]), "z": t.z_now()}
            self.attempts[self.say_seq] = rec
            self.pending[t.id] = rec                        # an earlier unsettled attempt stays in self.attempts
            d["delivery"] = "pending"
            d["attempt"] = self.say_seq
''')

# =================================================================== G: coverage knows its source
edit("hazard_layer.py", '''                t.warned = (now, t.z_now(), "covered by a region warned just before")
                self.n["covered_by_baseline"] += 1
''', '''                t.warned = (now, t.z_now(), "covered by a region warned just before")
                # v9.5 G: if the warning that region came from is still undelivered, this coverage depends on it
                src_aid = cov[6] if len(cov) > 6 else None
                t.cover_src = src_aid if src_aid in self.attempts else None
                self.n["covered_by_baseline"] += 1
''')

print(f"{OWN}: built from {PREV}; hazard-layer attempt numbers and region-coverage source added")
