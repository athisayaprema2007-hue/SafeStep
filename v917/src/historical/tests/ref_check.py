#!/usr/bin/env python3
"""Audit (2026-11-14): does our depth preprocessing explain the ~1.6x bias?
Runs the OFFICIAL reference pipeline (HF DPTImageProcessor + PyTorch model, CPU) on the saved tape-check frames,
and the same PyTorch model at other input sizes, then measures the same hand-drawn bag boxes with object_depth().
Also compares with the deployed TensorRT engine's saved depth map for the same frame (depth_00.npy).
Run with ~/safestep/.venv-export/bin/python."""
import os
import sys

import numpy as np
import torch
from PIL import Image
from transformers import AutoImageProcessor, AutoModelForDepthEstimation

sys.path.insert(0, os.path.expanduser("~/safestep/dev_v77"))
import depth_est as de  # noqa: E402

HF = os.path.expanduser("~/safestep/models/depth/hf")
P = os.path.expanduser("~/safestep/dev_v77/logs/tape_probe")
CASES = [("bag_1.5b", 1.5, (478, 694, 596, 720)), ("bag_2.0", 2.0, (626, 590, 728, 660)),
         ("bag_2.5", 2.5, (624, 536, 712, 598)), ("bag_3.0b", 3.0, (496, 526, 570, 578))]
proc = AutoImageProcessor.from_pretrained(HF)
model = AutoModelForDepthEstimation.from_pretrained(HF).eval()
MEAN = np.array([0.485, 0.456, 0.406], np.float32)
STD = np.array([0.229, 0.224, 0.225], np.float32)


def manual(img, w, h, resample=Image.BICUBIC):
    x = np.asarray(img.resize((w, h), resample), np.float32) / 255.0
    x = ((x - MEAN) / STD).transpose(2, 0, 1)[None]
    with torch.no_grad():
        return model(pixel_values=torch.from_numpy(np.ascontiguousarray(x))).predicted_depth[0].numpy()


rows = []
for tag, true, box in CASES:
    img = Image.open(os.path.join(P, tag, "frame.jpg")).convert("RGB")
    inp = proc(images=img, return_tensors="pt")
    with torch.no_grad():
        ref = model(**inp).predicted_depth[0].numpy()
    res = {"ref_processor %dx%d" % (ref.shape[1], ref.shape[0]): ref,
           "torch 518x294 (ours)": manual(img, 518, 294),
           "torch 714x406": manual(img, 714, 406),
           "TensorRT 518x294 (deployed)": np.load(os.path.join(P, tag, "depth_00.npy"))}
    line = [f"{tag} true {true:.1f} m"]
    for k, dmap in res.items():
        z, info = de.object_depth(dmap, box, 1280, 720, None)
        line.append(f"{k}: {z:.2f} ({z / true:.2f}x)" if z else f"{k}: none")
        rows.append((tag, true, k, z))
    print(" | ".join(line), flush=True)
print("\nratio estimate/true per input size (median over positions):")
for k in sorted({r[2] for r in rows}):
    r = [z / t for _, t, kk, z in rows if kk == k and z]
    print(f"  {k:30} median {np.median(r):.2f}x  range {min(r):.2f}-{max(r):.2f}")
