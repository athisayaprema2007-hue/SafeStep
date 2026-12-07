# SafeStep v7.6b DEV: gap-tolerant confirmation (2026-11-13)

**Status: DEV, NOT VALIDATED.** Development footage only; no fresh live check yet. v7.5 is preserved unchanged
(`~/safestep/proto_v75`, detect_demo.py md5 4cab181a). The dev copy is `~/safestep/dev_v76`.

## Confirmed cause (with logs)
- **Code path:** `Tracker.update` drops a track after more than `max_missed = 10` frames without a detection.
  The next detection of the same object starts a NEW track with an empty confirmation history (`Track.inside`).
  The v7.5 rule "6 of the last 8 frames in the path" also counts every missed frame against the object.
- **Logged example** (tests/why_new_track.py, pillow, round 2): all 14 new tracks for the same pillow were
  "DELETED (no detection for > 10 frames)". 0 came from a label change, 0 from a lost box match, 0 from low overlap, 0 from the
  floor/YOLO barrier. Example: `16:50:33.776 DELETE #7 bed after 6 hits, NOT alerted` -> `16:50:34.329 NEW #8 bed
  (IoU 0.99 with #7): DELETED`.
- **Live vs replay:** same frames and timestamps (13 fps, 0 drops, no backlog, capture 0.6 ms, same floor-model
  phase). The detector output differs in 7% of frames between the live camera image and the saved JPEG, because the
  pillow's confidence of about 0.45-0.48 is close to the 0.40 threshold. One frame decided 5/8 vs 6/8.
- **Label flicker:** SUSPECTED contributor only; it was never shown to cause a reset.

## Fix (dev only)
1. Revival: a detection within 2 s where a track was lost (IoU > 0.5, any label or source) continues that track.
2. Confirmation: 6 in-path DETECTIONS within 1.5 s (in addition to the v7.5 rule); gaps no longer count against.
3. v7.6b: a revival after > 80 px of camera motion (the camera-turn threshold) gets a NEW identity, so it never inherits
   "already warned". It keeps only the detection evidence.
Uncertain names still give the generic "Obstacle ahead".

## Tests (tests/test_v76.py): 10/10 pass
Gaps + label changes: v7.5 never warns in 15 s, v7.6b at 6.1 s, once. Label flicker without gaps: unchanged
(0.33 s). Two objects side by side: never merged. New hazard: warned. Sparse/brief spurious detections: no warning.
Revival limited to 2 s. **Exact failure** (warned, dropped, camera turns 678 px, different object at the old spot):
warned by v7.6b; NOT warned with the fix switched off (the test catches the failure). Still camera: no repeat.
Existing suites on dev: filter 17, repeats 18, naming 18, floor 27, health 11, speaker 8 - all pass.

## Development footage, v7.5 vs v7.6b, event by event (7 recordings, 66 min)
| | Result |
|---|---|
| **Missed first warnings** | **0.** The 3 warnings only in v7.5 (walk) are 2 repeats of unmoved objects (11:26:55, 11:30:32; frames checked) and the drawer unit at 11:27:25, which v7.6b warned 16.5 s EARLIER as "oven" (11:27:08.7) |
| **Timing, same events** | 78 matched: 20 earlier (up to 0.90 s), 56 same, 2 later (+0.07 and +0.08 s) |
| **Timing, same object** | 2 objects warned earlier: 13.5 s (refrigerator/tv) and 7.3 s (surfboard) |
| **Repeats (program's own label)** | v7.5 17, v7.6b 16; plus 2 v7.5 repeats of unmoved objects not given by v7.6b |
| **Extra warnings (v7.6b only)** | 8: near and in the path: box on the floor (11:29:12), door (11:35:56), pillow 2.7 s before v7.5's first warning (11:31:01.5; followed by a second warning 2.7 s later, possibly the same pillow); far ahead in the path: drawer unit or door (11:26:03, 11:26:38, 11:27:08 "return", 11:33:42); **beside the path, far: drawer unit (20:20:09) - not justified** |
| Cue test (known placements) | 6/6 matched; the pillow decided 0.22 s and 0.55 s earlier; no misses, extras or repeats |
| Over-current | 0 throughout |

Corrections made during the work: (1) the first explanation, "label flicker restarts confirmation", was wrong. (2) The "682 px
camera turn" was a bug in my diagnostic (motion summed over several loss episodes); the real gap motion was 73 px.

## Remaining limits
Footage replays cannot show the main live benefit: even v7.5 warned quickly on the saved JPEGs. The improvement
seen live (0.3 s / 2.9 s / about 20 s for the same pillow) needs a fresh live check. Objects the detector never detects
(e.g. the held box) are still missed: the fix cannot create detections.
