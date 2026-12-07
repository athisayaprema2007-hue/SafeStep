# SafeStep v7.9 DEV: why the bag and stool never qualified, class-independent obstacle proposals, scheduler review (2026-11-14 night)

v7.5 (muted) and v7.8 are unchanged. v7.9 lives in `~/safestep/dev_v79` (copy of v7.8). Proposals are **overlay + log only**: never spoken, never a warning candidate. Metre announcements stay disabled. All work below is offline on saved footage; no new placements were requested.

## 1. Trace: the handbag and stool through every stage (saved footage, `dev_v79/tests/trace_scene.py`)
Two saved scenes from the 2026-11-14 live check, hand-marked object boxes:
- **A** 22:06:15-22:06:40 (75 frames sampled), camera aimed down the strip, bag ~1.7 m, stool ~2.7 m.
- **B** 22:03:45-22:03:56 (57 frames), same objects, camera tilted higher and darker exposure.

| Stage | Handbag | Stool |
|---|---|---|
| 1. Detector (YOLO, live threshold 0.40) | **Named "handbag" in 75/75 frames (A), but confidence 0.23-0.37 (median 0.31) - every frame below 0.40.** B: 5/57 frames >= 0.40; label flips handbag / suitcase / refrigerator. Failure = confidence threshold, not a missing class. | No detection at any confidence >= 0.05 in A (0/75). B: "refrigerator" in 10/57 frames. Failure = no class AND no low-confidence hit. |
| 2. Corridor test (if a perfect box existed) | in path (covers 37 % / 30 % of corridor width) | in path (60 % / 45 %) - **not the failure** |
| 3. Floor segmentation | **Black bag on dark wood labelled floor (75 %) / unknown (25 %), 0 % "not floor" (A).** B: 16 % not floor. The floor path cannot see it. | 31 % not floor, 45 % unknown (A). The white face is seen as "not floor" where it lies inside the corridor. |
| 4. Region extraction (floor_candidates) | A: no "not floor" region at all. B: when it appears, it is **merged into one region spanning x 360-870 px** (bag = 14 % of it) with the drawer and bed edges, joined along the corridor's top band. | A: only 23 % of its box lies inside the corridor polygon (corridor top edge at 0.45 x height = y 324; stool base ~y 350). B: 24/57 regions rejected "base too high in image" (near line 0.6 x height = y 432); 31/57 merged into the same large region (stool = 46 %). |
| 5. Depth (one sample, model units, relative only) | known 75/75 (A), median 3.45 | known 75/75 (A), median 4.93 - order correct, ratio 1.43 (true ~1.59) |
| 6. Tracking / eligibility | No track of its own. B: its pixels fall inside the large unlabelled region whose track was warned at the start of the session -> "already alerted", remembered while the camera is still (up to 600 s). | Same: inside the already-alerted region, or no track. |

So there are **five separate failures**, not one missing class: (1) the bag is detected but below the confidence threshold; (2) the floor model calls a dark object on a dark floor "floor"; (3) the corridor polygon's top edge and the floor path's near line exclude an object whose base is at ~2.7 m in this camera pose; (4) region extraction merges everything non-floor inside the corridor (drawer edge, bed edge, objects) into one region; (5) that merged region inherits an old warning, so a new object inside it is never a new candidate. Depth, by contrast, separated and ordered both objects in every frame.

## 2. Class-independent obstacle proposals (`dev_v79/obstacle_proposals.py`, overlay + log only)
Uses only the depth map and the floor map. It never asks YOLO what the object is, and never needs the floor model to call the object "not floor".
- **Floor geometry.** For a flat floor, inverse depth is linear in the image: 1/z = a*u + b*v + c. This is fitted robustly to floor-labelled pixels (trimmed least squares). For every pixel, **h = 1 - z*(a*u + b*v + c)** is its height above the fitted floor as a fraction of camera height. The depth model's global scale error (~1.5x) cancels out, because the floor is fitted with the same depths (synthetic test 3).
- **Near floor is not an obstacle.** A floor pixel close to the camera has small depth but h ~ 0. Only pixels standing up from the floor (h >= 0.10, about 10 cm at waist height; tentative) are kept. Rug and cables stay below.
- **Standing in the path.** Each raised pixel's foot point (the floor row whose fitted depth equals its depth) must lie inside the walking corridor. Walls and doors beyond the corridor's reach drop out even where the depth model blurs them into an object.
- **Separation.** Pieces are split at depth steps and by a two-cluster depth split (>= ~16 % apart), so a bag in front of a stool, or a stool in front of a door, become separate proposals.
- **Rejecting false proposals.** Size rule: pixels x depth^2 >= 3000 (~9 x 9 cm; tentative). **Upright rule:** a proposal whose inverse depth still rises with the row at >= 65 % of the floor's own rate is a floor patch the depth model bent upwards, not an object (tentative; footage values below).
- **Guards (no proposals, reason logged):** fewer than 400 floor pixels, floor-fit residual > 4 % of camera height, implausible horizon.
- **Tests:** `tests/test_proposals_v79.py` 11/11 (synthetic pinhole scenes): flat floor, box the floor model mislabels, 1.5x scale error, near floor, bent floor patch, bag in front of stool, wall beyond / inside the corridor, no floor, tiny object, NaN depth. v7.8 suites still pass.

### Results on saved footage (offline, `tests/prop_eval.py`)
| Scene | Result |
|---|---|
| A bag/stool 22:06 (75 frames) | **bag own proposal 75/75, stool 75/75, both separate 75/75, depth order right 75/75** (bag 3.45 vs stool 4.92, model units). Also proposed every frame: the drawer side and bed side, real structures at the corridor polygon's bottom edges, beside the 80 cm strip. |
| B bag/stool 22:03, darker, camera higher (57) | bag 33/57, stool 44/57, both separate 33, order right 33/33. Also the closed door at the end of the walkway (real; the "walls and doors" gap). 2 frames had no proposals (fit residual guard). |
| C1-C3 clear floor with flat litter, 20261113-164547 (332 frames) | **no proposal on the open floor or the litter**, except 1 frame. The persistent proposal is the dressing table where the walkway ends (a real obstacle). Before the upright rule, C3 had a bent-floor false proposal in 49 frames; with it, 0. |
| P1 pillow on the floor (76) | pillow proposed 76/76 (h 0.38) |
| N1 bed/TV view without floor, walk 20261112 (35) | 0 proposals; guard "too few floor pixels" 35/35 |

Upright-rule values seen (slope ratio): dressing table 0.00, stool 0.13, bag 0.27 (max 0.79), pillow 0.47, bent floor 1.06-1.11. **The 0.65 threshold, the 0.10 height and the size rule were set on this same footage, so these are development results, not an independent evaluation.**

### Live-like check (paced replay of 22:02:30-22:06:55, `tests/depth_replay.py --realtime [--proposals]`)
- **Warnings identical** with and without proposals: 13 = 13 (time, track, label, box).
- Read-to-decision: median 48.7 vs 49.8 ms, p95 105 vs 102 ms (no measurable cost to the warning loop). Proposals run in their own thread: 1,050 depth maps, median 62 ms each.
- What the warning path did with the 4,507 in-path proposals: 36 % fell on an **already-warned** unlabelled region, **30 % had no track at all**, 14 % lay on a "bed" track judged beside the path, and 10 % on an already-warned person. This is the coverage gap the proposals expose.

Not done: proposals are not fed to the tracker or spoken. Before any use in warnings they need temporal persistence (the tracker's 6-of-8 rule), a look at the corridor polygon (the drawer and bed edges are inside it at the bottom), and an evaluation on footage not used to set the thresholds.

## 3. Scheduler review: should warnings consider ongoing hazards?
**How it works now:** ObstacleFilter is an announce-once event queue. An object becomes a candidate only before its first warning. Once warned it is "already alerted" and remembered (up to 600 s with a still camera). The ranking rule, and the v7.8 depth shadow, run only when two NOT-yet-warned objects confirm on the same frame or inside the same 1 s gap.

**What the 3 h 20 min live log shows (`tests/sched_count.py`, 161,444 frames):**
- 2+ tracks in the path at once: **6,453 frames (4.0 %)**, 920 episodes, 12.4 min in total (longest 163 s).
- 2+ already-warned tracks in the path: 4,744 frames (2.9 %).
- 2+ NEW candidates on the same frame, or waiting in the same gap: **0**.
- The replays gave 0 contested selections in 70 too.

**Conclusion: yes.** Multiple hazards in the path are routine, but the scheduler never compares them. It only orders first announcements, and those almost never coincide. A further "ranking test" of the current scheduler would test a branch that essentially never runs, so none was built.

**Recommended direction (not built; review only):**
1. Keep first warnings exactly as now: announce a newly confirmed object at once. Never make it wait for depth.
2. Add a separate **ongoing-hazard state**: every in-path hazard currently present, warned or not (later also persistent proposals), ordered by depth/foot row. Speak only on state changes, rate-limited and with hysteresis:
   - the nearest hazard changes to a different object (beyond the band, persisting >= 0.5 s);
   - the nearest hazard has come clearly closer since it was last mentioned;
   - the path has cleared.
3. Run it first in shadow mode next to the real warnings, on walking footage where the wearer approaches things (e.g. the 20261112 walk), and score how often it would speak and whether its order matches the tape-check ordering evidence.
4. Fix region inheritance first: a new object merged into an old warned region must not inherit "already alerted". Depth-split proposals are one way.

## 4. WILLEN A2DP: diagnosed and restored (voice stayed muted throughout)
- **Cause.** WILLEN dropped at ~21:57 with its battery at **5 %** (PulseAudio log). Afterwards BlueZ refused every A2DP connection with "a2dp-sink profile connect failed: Device or resource busy". That is BlueZ's state for a service stuck "disconnecting". WILLEN could only connect as handsfree (HFP, mono 16 kHz), whatever the phone did.
- **Ruled out:**
  - The speaker or phone: the busy error stayed after the phone's Bluetooth was off and after a clean single reconnect with v7.5 stopped.
  - PulseAudio: restarted at 22:14, its A2DP endpoints registered cleanly, still busy.
- **Fix.** `sudo systemctl restart bluetooth` (owner typed the password, 22:43) -> reconnect -> **A2DP available, profile a2dp_sink**. Saved setup restored: WILLEN A2DP as default output, 80 %, not muted. No sound was played.
- **If it happens again:** WILLEN offers only handsfree and the log says "a2dp-sink ... busy" -> restart the Bluetooth service, then reconnect. Keep WILLEN charged.

## 5. State at 22:49
- v7.5 (4cab181a, unchanged) running, **muted**, audio to WILLEN A2DP. ESP32 not on USB ("ESP32 USB link down"), so the status is degraded; the cable needs checking (not touched).
- v7.8 (8268d1ae) unchanged.
- v7.9: detect_demo d1f33700, obstacle_proposals f2bb7001, `SHA256SUMS_v79.txt`. Start: `~/safestep/dev_v79/start.sh --start-muted` (stops v7.5/v7.8/v7.7 first; `--depth` also enables proposals). Back to v7.5: `~/safestep/dev_v79/stop.sh --restore-v75`.
- Backup `safestep-backups/safestep-dev_v79-20261114-2249.tgz`, sha256 19db01b507ff4b127046761e86df0abda8e3b2e5afc21e0d6cab4cae728badae (same on Jetson and laptop). Sources and example overlays in `pending_v79/`.
- NVIDIA SDK Manager offered JetPack 7.2.1: declined (would reflash; engines are built for L4T R36.4.4 / TensorRT 10.3).
- **No new placements are needed before the next software step.** The saved bag/stool scene already gives meaningful proposals without flooding clear floors (section 2). A future physical check should wait until proposals have temporal persistence and the corridor-edge question is settled.
