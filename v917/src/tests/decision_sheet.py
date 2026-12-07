#!/usr/bin/env python3
"""Contact sheet of the CURRENT run's shadow decisions (from hazard.jsonl) in one or more replay output folders.
  decision_sheet.py OUT.jpg FOLDER [FOLDER ...]   (saved footage only)"""
import json
import os
import sys

import cv2
import numpy as np

out, folders = sys.argv[1], sys.argv[2:]
fs = []
for fo in folders:
    for line in open(os.path.join(fo, "hazard.jsonl")):
        d = json.loads(line)
        if d.get("kind") in ("new", "urgent"):
            f = os.path.join(fo, "shadow_%s_%s.jpg" % (d["wall"].replace(":", ""), d["ptrack"]))
            if os.path.exists(f):
                fs.append(f)
tiles = []
for f in fs:
    t = cv2.resize(cv2.imread(f), (320, 180))
    cv2.putText(t, os.path.basename(f)[7:-4], (3, 176), 0, 0.42, (0, 255, 255), 1)
    tiles.append(t)
if not tiles:
    sys.exit("no decisions")
while len(tiles) % 6:
    tiles.append(np.zeros_like(tiles[0]))
cv2.imwrite(out, np.vstack([np.hstack(tiles[k:k + 6]) for k in range(0, len(tiles), 6)]), [cv2.IMWRITE_JPEG_QUALITY, 70])
print(len(fs), "decisions")
