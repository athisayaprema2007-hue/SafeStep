#!/usr/bin/env python3
"""Save ONE picture of what SafeStep's window shows on display :1 (owner approved 25 Nov). usage: grab_view.py OUT.jpg"""
import os
import subprocess
import sys

import numpy as np
from PIL import Image

os.environ["DISPLAY"] = ":1"
raw = subprocess.run(["xwd", "-root", "-silent", "-display", ":1"], capture_output=True, check=True).stdout
h = np.frombuffer(raw[:100], ">u4")
hdr, depth, w, hgt, bpp, bpl, ncol = int(h[0]), int(h[3]), int(h[4]), int(h[5]), int(h[11]), int(h[12]), int(h[19])
off = hdr + ncol * 12
a = np.frombuffer(raw[off:off + bpl * hgt], np.uint8).reshape(hgt, bpl)[:, :w * (bpp // 8)].reshape(hgt, w, bpp // 8)
img = Image.fromarray(a[:, :, [2, 1, 0]])          # BGRX -> RGB
img.save(sys.argv[1], quality=88)
print("saved", sys.argv[1], img.size)
