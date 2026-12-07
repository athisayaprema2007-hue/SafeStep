#!/usr/bin/env python3
"""Launch-check helper (silent): runs a script exactly as `python3 script args...` would, and every 2 s writes the
source file of every loaded non-stdlib module to OUT (JSON). Usage: module_probe.py OUT script.py [args...]"""
import json
import os
import runpy
import sys
import threading
import time

out, script, args = sys.argv[1], os.path.abspath(sys.argv[2]), sys.argv[3:]
STD = (os.path.dirname(os.__file__),)


def dump():
    while True:
        mods = {}
        for name, m in list(sys.modules.items()):
            f = getattr(m, "__file__", None)
            if f and not f.startswith(STD) and "site-packages" not in f and "dist-packages" not in f:
                mods[name] = os.path.realpath(f)
        tmp = out + ".tmp"
        with open(tmp, "w") as fh:
            json.dump({"t": time.time(), "script": script, "argv": args, "sys_path0": PATH0, "modules": mods},
                      fh, indent=1, sort_keys=True)
        os.replace(tmp, out)
        time.sleep(2)


sys.argv = [script] + args
sys.path[0] = os.path.dirname(script)          # what `python3 script.py` does
PATH0 = sys.path[0]                            # at launch (the demo later prepends its floor folders)
threading.Thread(target=dump, daemon=True).start()
runpy.run_path(script, run_name="__main__")
