#!/usr/bin/env python3
"""Render the --guide phrases (and Buddy's fixed conversation cues) into the build's voice cache with the build's
own VoiceCache (Piper). No sound is played. Usage: prerender_guide.py BUILD_DIR"""
import os
import sys
import time

B = os.path.realpath(sys.argv[1])
sys.path.insert(0, B)
import voice_cache                       # noqa: E402
import detect_demo as dd                 # noqa: E402

ph = dd.guide_phrases(dd.COCO[:80], True)
print("phrases:", len(ph), "already cached:", sum(1 for p in ph if voice_cache.cached(p)), flush=True)
vc = voice_cache.VoiceCache(ph, log=lambda m: None)
t0 = time.time()
while time.time() - t0 < 1500:
    n = sum(1 for p in ph if voice_cache.cached(p))
    if n == len(ph):
        break
    time.sleep(3)
n = sum(1 for p in ph if voice_cache.cached(p))
print(f"cached {n} of {len(ph)} after {time.time() - t0:.0f} s; Piper ok: {vc.ok}", flush=True)
for p in ph:
    if not voice_cache.cached(p):
        print("MISSING:", p)
print("example:", ph[3], "->", voice_cache.cached(ph[3]))
