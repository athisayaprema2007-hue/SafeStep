# SafeStep dev_v96: two findings of the live listening check of v9.5 (2026-11-15)

**Not validated. Nothing here shows the system is dependable, that a warning is audible, or that walking is safe.** `dev_v96` itself has never run on the live camera and none of its speech has been played. The findings come from a live check of `dev_v95`; the fixes are shown only with software checks: silent stand-in players, one case with the real file player on a file of digital silence, one non-starting launch check, and one run of the real main loop on older saved frames with the voice off.

- Build: `~/safestep/dev_v96`, produced from `dev_v95` by `tests/make_v96.py` (rebuildable; every edit asserts its anchor). The same change as a diff: `v95_to_v96.patch`.
- Untouched: `proto_v75`, `rc_v90`, `dev_v91` to `dev_v95` source files (reviewed v9.5 hashes unchanged: detect_demo `21a5d9a9...`, hazard_layer `47c6d03d...`). The live check left a Python cache folder and text logs inside `dev_v95`.
- Scope: the two live findings only. No feature, no perception threshold, no change to when a warning is decided. Announced-area suppression off; new-layer speech off unless `--hazard-speak`.

## Exact build hashes (dev_v96)
| File | sha256 |
|---|---|
| detect_demo.py | 404b575c36e4fa3fe07cea66075756c866cbd8826c6d16c0716a0b7c4dcf3fda |
| hazard_layer.py | 47c6d03de534741e1be3fdc0424787f30333f3acd19b66b2ee30a65ad176692d (unchanged) |
| supervisor.py | 86256ae0e7f16257b5bf0175b2dc4f5878718c00416d46cdcba5c369dc9017d8 (unchanged) |

Every file of the build: `dev_v96/SHA256SUMS_v96.txt`. Changed besides `detect_demo.py`: `start.sh`, `tests/run_tests.sh`, `historical/README.txt` (build name only); the v9.5 README and checksum list moved to `historical/docs/`.

## The live check of dev_v95 that produced the findings
Evidence: `evidence/live_v95/` (`MUTED_CHECK_SUMMARY.txt`, `LISTEN_CHECK_SUMMARY.txt`, `listen_round.sh`). The owner was asked before the camera opened and before each sound.
- **Muted check** (`start.sh --start-muted --no-buddy`, 18:47 to 18:51): started muted, about 14.6 fps, loaded from `dev_v95` with the reviewed hashes, 0 spoken lines, 0 images. The demo was killed once; the supervisor restarted it in 6.0 s, still muted. ESP32 was not connected.
- **Listening check, first part only** (`--start-muted --hazard-speak --no-buddy --no-sensors`; unmuted by signal for 40 s at 80 %, then again for 30 s at 100 % at the owner's request). Each round: "Voice on." and two hazard-layer warnings in the Piper voice. Each warning had its own attempt number and was settled by its own report.
- **Not done:** no existing-filter warning occurred; urgent interruption and old-voice fallback were not run. Buddy and the microphone were off; the distance sensors were off.
- The owner has not yet said what was heard. The statements below rest on the logs.

## Finding L1: a stopped clip was reported "completed"
- Live: "Obstacle on your left. Please pause." (2.28 s clip) was stopped after 1.41 s and "Obstacle ahead. Please pause." (2.04 s) after 1.66 s; both delivery reports said `completed`.
- Cause, confirmed on the Jetson with a file of digital silence: **`paplay` exits with code 0 when it is stopped by SIGTERM.** `_watch` returned "completed" for exit code 0 before it looked at who had ended the playback. Every stand-in player in my tests and in the reviews exits with -15 when stopped, so no synthetic test could see this.
- Effect on the real audio path: any stopped clip counted as delivered, however little had played, including one stopped by mute or by an urgent warning in its first fraction of a second.
- Fix (S): the status is decided by who ended the playback. Ended by the Speaker (interruption, mute, obstruction gone, waiting warning, shutdown) gives `cut:<played>:<needed>`; ended by itself with exit code 0 gives `completed`. The delivery rule (cut counts as delivered only if played >= needed) is unchanged.

## Finding L2: hazard-layer warnings were cut off mid-sentence
- Live, second round: both warnings were stopped as "no longer valid" after their protected 1.3 s. The Speaker stops a warning when its validity test has been false for 0.6 s; for the hazard layer that test is "track seen within 0.8 s", and on the live scene the proposal tracks drop out for that long.
- Fix (K), the owner's decision on 2026-11-15: a hazard-layer warning that has **started** is not stopped by its validity test. Unchanged: a queued warning whose obstruction has gone is dropped before it starts; mute, an urgent warning, and a waiting warning after the protected part still end it; the playback limit still applies. Only the hazard layer's speech call opts in (`finish_once_started`); the existing filter's warnings and every other caller behave as before.
- Cost, accepted by the owner: a sentence about an obstruction that left in the last second or two is finished.

## Focused results: `tests/test_live_v96.py`, same file against both builds
| Build | Lines passed | Lines failed | detect_demo sha256 (16) |
|---|---|---|---|
| dev_v95 (before) | 8 | 6 | 21a5d9a9942acebf |
| dev_v96 (after) | 14 | 0 | 404b575c36e4fa3f |

- dev_v95 fails S1, S3, S6, K1, K4, K7. It passes the controls S2, S5, K2, K3, K5, K6.
- **S4 and S7 pass on dev_v95 by timing, not by design**: if the stopped player has not yet exited when its code is read, the old code also says "cut". They are not evidence that v9.5 handled those cases.
- S6 uses the real `paplay` on a 3 s file of digital silence (nothing audible) and prints the exit code it observed (0). Where `paplay` or a sound server is missing it prints `SKIP` and is not counted.

Regression: the v9.5 reviewer's three checks (the versions that pass attempt numbers), unmodified, all exit 0 on dev_v96 (`evidence/reviewer_checks_v96/`). Full run (`tests/run_tests.sh`): **29 of 29 test files pass, 0 loaded another build, runner exit 0**, every log with provenance. The 28 earlier files are unchanged.

## Main loop on older saved frames (voice off, no camera)
700 frames, real `main()`: exit 0, no traceback, image saving reported off, 0 images written, 0 SafeStep processes left. This run logged three urgent decisions (P1, P3, P6). **The varying count (two or three) is still unexplained**; no trace was made and nothing here is claimed to explain it.

## Not fixed / not shown
- **Seen live, not changed:** in the first round the first warning was ended after 1.57 s of 2.28 s by the second, equal-priority warning ("waiting warning after the protected part", established behaviour with its own tests). With S that end is now reported as cut (and delivered, since 1.57 >= 1.3). Whether an equal-priority warning should wait for the sentence to finish is a design question for the owner.
- **Seen live, not changed:** "Voice on." was stopped after 0.03 s by a warning and repeated after it.
- "Delivered" still means the player ran for long enough or to its end. It does not mean the sound was audible. The protected 1.3 s is shorter than either warning clip, so a "delivered" cut can still lack the words "Please pause."
- A decision made while muted has no attempt number; its `dropped:muted` report goes through the best-guess rule for number-less reports and can be matched to an earlier open attempt of the same track (found by reading after the v9.5 review; not tested, not changed).
- Not run live on any build: an existing-filter warning in this session, urgent interruption, old-voice fallback, Buddy.
- Everything listed as open in the v9.5 and earlier READMEs (`historical/docs/`) remains open, including the 15 s no-report limit, repeated warnings after a failure, recognition misses, distance, low/narrow/bottom-edge objects, GPU-stall recovery and sensors.
- `start.sh` of dev_v96 (a real start) was not executed. Only `--check` was.

## Package layout
- `v95_to_v96.patch`, `PACKAGE_EXCLUDED.txt`
- `dev_v96/`: code, tests, `tests/make_v96.py`, `tests/test_live_v96.py`, `historical/`
- `evidence/`: `STATUS.txt`, `live_cases_before_dev_v95.log`, `live_cases_after_dev_v96.log`, `reviewer_checks_v96/`, `review5_checks/` (those scripts and their hashes), `after/SUMMARY.txt` and one log per test file, `start_check_dev_v96.txt`, `main_loop_saved_frames_dev_v96.log`, `run_v96_all.sh`, `live_v95/` (the live check of dev_v95)
- No images, video, audio, model weights, transcripts or credentials. The compiled Pico firmware is not included.
