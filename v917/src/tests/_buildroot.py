#!/usr/bin/env python3
"""v9.2: every test names the build it tests, proves which files it loaded, and fails with a non-zero exit status.

ROOT = $SAFESTEP_BUILD if set, else the build this tests/ folder belongs to. A test must import SafeStep modules only
from ROOT (shared, version-independent folders ~/safestep/floor and ~/safestep/tof are allowed). finish() prints the
path and sha256 of every loaded SafeStep module and exits 3 if any came from another build, 1 if a check failed."""
import hashlib
import importlib.util
import os
import sys

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.realpath(os.path.expanduser(os.environ.get("SAFESTEP_BUILD") or os.path.dirname(TESTS)))
SAFESTEP = os.path.realpath(os.path.expanduser("~/safestep"))
SHARED = [os.path.join(SAFESTEP, "floor"), os.path.join(SAFESTEP, "tof")]


def use(*subdirs):
    """Put ROOT (and ROOT/<subdir>) first on the import path."""
    for s in reversed(("",) + subdirs):
        p = os.path.join(ROOT, s) if s else ROOT
        if p in sys.path:
            sys.path.remove(p)
        sys.path.insert(0, p)
    return ROOT


def load(name, relpath):
    """Import ROOT/<relpath> under the module name `name` (for files that cannot be imported by name)."""
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, relpath))
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def sha(path):
    try:
        return hashlib.sha256(open(path, "rb").read()).hexdigest()
    except OSError as e:
        return f"unreadable:{e}"


def loaded():
    out = []
    for name, m in sorted(sys.modules.items()):
        f = getattr(m, "__file__", None)
        if not f:
            continue
        p = os.path.realpath(f)
        if not (p.startswith(SAFESTEP + os.sep) or p.startswith(ROOT + os.sep) or p.startswith(TESTS + os.sep)):
            continue                                  # (a build outside ~/safestep is still reported)
        where = ("build" if p.startswith(ROOT + os.sep) else "tests" if p.startswith(TESTS + os.sep)
                 else "shared" if any(p.startswith(s + os.sep) for s in SHARED) else "OTHER BUILD")
        out.append((name, p, sha(p), where))
    return out


_printed = [False]


def _at_exit():
    """v9.3 R4: provenance in EVERY test log, also for tests that end with their own sys.exit(). A module loaded from
    another build turns the exit status into 3."""
    if _printed[0]:
        return
    _printed[0] = True
    mods = loaded()
    print(f"BUILD ROOT {ROOT}")
    for name, p, h, where in mods:
        print(f"PROVENANCE {where:11s} {name:22s} {p}  sha256 {h[:16]}")
    wrong = [m for m in mods if m[3] == "OTHER BUILD"]
    sys.stdout.flush()
    if wrong:
        print(f"WRONG BUILD: {len(wrong)} module(s) loaded from outside {ROOT}", flush=True)
        os._exit(3)


import atexit  # noqa: E402

atexit.register(_at_exit)


def finish(fails, summary=None):
    """Print the verdict and the provenance, then exit: 0 all passed, 1 failed checks, 3 wrong build loaded."""
    _printed[0] = True
    mods = loaded()
    wrong = [m for m in mods if m[3] == "OTHER BUILD"]
    print(f"BUILD ROOT {ROOT}")
    for name, p, h, where in mods:
        print(f"PROVENANCE {where:11s} {name:22s} {p}  sha256 {h[:16]}")
    if wrong:
        print(f"WRONG BUILD: {len(wrong)} module(s) loaded from outside {ROOT}")
    print(summary or ("ALL PASSED" if not fails else f"{fails} FAILED"))
    sys.stdout.flush()
    sys.exit(3 if wrong else (1 if fails else 0))
