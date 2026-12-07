#!/usr/bin/env python3
"""Build dev_v914 (SafeStep v9.14) from dev_v913 (read only): ONE fix and the means to check it.

L launcher   v9.11 added "--sensor-voice" to the supervisor's demo command and put a COMMENT in the middle of that line.
             The rest of the line, `+ ([] if a.no_buddy else ["--buddy"])`, became part of the comment, so since v9.11
             the demo was started WITHOUT its Buddy link and no Buddy reply could reach the speech queue (live
             2026-11-22 21:16: "cannot reach the demo's speech socket ... not spoken"). The line is restored.
T harness    tests/main_harness.py always built its own argument list (with --buddy in it), which is why the saved-
             frame runs never showed the fault. With SAFESTEP_HARNESS_EXACT_ARGS=1 it now runs the demo with exactly
             the arguments it is given, so tests/test_launch_v914.py can run the REAL launch configuration."""
import os
import shutil

D = os.path.expanduser("~/safestep/dev_v914")
SRC = os.path.expanduser("~/safestep/dev_v913")
OWN, PREV = os.path.basename(D), os.path.basename(SRC)

if not os.path.isdir(D):
    def _skip(d, names):
        if os.path.realpath(d) == os.path.realpath(os.path.join(SRC, "logs")):
            return names
        return [n for n in names if n == "__pycache__" or n.endswith(".pyc")]
    shutil.copytree(SRC, D, symlinks=True, ignore=_skip)
for _f in ("detect_demo.py", "supervisor.py", "start.sh", os.path.join("tests", "run_tests.sh"),
           os.path.join("historical", "README.txt"), os.path.join("tests", "main_harness.py")):
    shutil.copy2(os.path.join(SRC, _f), os.path.join(D, _f))
os.makedirs(os.path.join(D, "historical", "docs"), exist_ok=True)
for _f in ("README_V913_REVIEW.md", "SHA256SUMS_v913.txt"):
    if os.path.exists(os.path.join(D, _f)):
        shutil.move(os.path.join(D, _f), os.path.join(D, "historical", "docs", _f))


def edit(path, old, new, count=1):
    p = os.path.join(D, path)
    s = open(p).read()
    n = s.count(old)
    assert n == count, f"{path}: anchor found {n} times, expected {count}:\n{old[:160]}"
    open(p, "w").write(s.replace(old, new))


# =================================================================== names of the build (no behaviour)
edit("start.sh", "# SafeStep dev_v913 (NOT VALIDATED)", "# SafeStep dev_v914 (NOT VALIDATED)")
edit("start.sh", "L=$HOME/safestep/logs/v913_$(date", "L=$HOME/safestep/logs/v914_$(date")
edit(os.path.join("tests", "run_tests.sh"), "OUT=${2:-$HOME/safestep/checks/audit_v913/after}",
     "OUT=${2:-$HOME/safestep/checks/audit_v914/after}")
edit(os.path.join("historical", "README.txt"), "historical/ - NOT PART OF dev_v913", "historical/ - NOT PART OF dev_v914")
edit("detect_demo.py", 'VERSION_LABEL = ("SafeStep v9.13 DEV (v9.12 + ', 'VERSION_LABEL = ("SafeStep v9.14 DEV (v9.13 + Buddy link '
     'restored in the launcher; ')

# =================================================================== L: the demo is started with its Buddy link again
edit("supervisor.py",
     '''                + ([] if a.no_sensors else ["--sensors", "--sensor-voice"])      # v9.11 C: sensor readings are spoken + ([] if a.no_buddy else ["--buddy"])''',
     '''                # v9.11 C: sensor readings are spoken.   v9.14 L: this comment sat INSIDE the next line since v9.11 and
                # swallowed the "--buddy" part, so the demo ran without its Buddy link. One option list per line now.
                + ([] if a.no_sensors else ["--sensors", "--sensor-voice"])
                + ([] if a.no_buddy else ["--buddy"])''')

# =================================================================== T: the harness can run the exact launch arguments
edit(os.path.join("tests", "main_harness.py"), '''try:
    detect_demo.main()''', '''if os.environ.get("SAFESTEP_HARNESS_EXACT_ARGS") == "1":
    # v9.14 T: run main() with EXACTLY the arguments given (the supervisor's own demo command), nothing added.
    # The camera and the window are still the stand-ins above; nothing else is replaced.
    sys.argv = ["detect_demo.py"] + extra
try:
    detect_demo.main()''')

edit(os.path.join("tests", "main_harness.py"),
     '''RC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # v9.4: the build this harness sits in''',
     '''# v9.4: the build this harness sits in.  v9.14 T: or the build named in SAFESTEP_BUILD (as every test does), so the
# launch check can run an EARLIER build's real launch arguments with this harness for the "before" record.
RC = os.path.realpath(os.path.expanduser(os.environ.get("SAFESTEP_BUILD")
                                         or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))''')

print(f"{OWN}: built from {PREV}; the launcher starts the demo with its Buddy link again")
