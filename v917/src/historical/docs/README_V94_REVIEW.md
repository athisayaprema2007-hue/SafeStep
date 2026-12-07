# SafeStep dev_v94: entry points, bounded fallback, cache revocation (2026-11-15)

**Not validated. Nothing here shows the system is dependable, that a warning is audible, or that walking is safe.** Results are synthetic software checks with stand-in players, one non-starting launch check, and one run of the real main loop on older saved frames with the voice off. `dev_v94` has never run on the live camera and none of its speech has been played. No launcher was started, the camera stayed closed, no sound was played.

- Build: `~/safestep/dev_v94`, produced from `dev_v93` by `tests/make_v94.py` (rebuildable; every edit asserts its anchor). The same change as a diff: `v93_to_v94.patch` (moved files appear as delete + add; the list is in `MOVED_TO_HISTORICAL.txt`).
- Untouched: `proto_v75`, `rc_v90`, `dev_v91`, `dev_v92`, `dev_v93` (hashes of the reviewed v9.3 files unchanged: detect_demo `ef2a3bbc...`, hazard_layer `f4e414b6...`).
- Announced-area suppression off by default; new-layer speech off unless `--hazard-speak`; no feature added.

## Exact build hashes (dev_v94)
| File | sha256 |
|---|---|
| detect_demo.py | d0eef7c3df5a834c80fc5fee9b50d723226bf01aaae630d129b4ca967ef786f8 |
| hazard_layer.py | 0aad021a6bf1e06947eeb31c72fa941f721ea7683f9b12d11ae5f6affd56b60d |
| supervisor.py | 86256ae0e7f16257b5bf0175b2dc4f5878718c00416d46cdcba5c369dc9017d8 |
| voice_cache.py, obstacle_proposals.py, prio_shadow.py, depth_est.py, buddy_link.py | unchanged from v9.3 (hashes in `evidence/after/SUMMARY.txt`) |

Every file of the build: `dev_v94/SHA256SUMS_v94.txt`.

## Focused results: `tests/test_review3_v94.py`, same file against both builds
| Build | Lines passed | Lines failed | detect_demo sha256 (16) | hazard_layer sha256 (16) |
|---|---|---|---|---|
| dev_v93 (before) | 2 | 15 | ef2a3bbc1fbcc8e6 | f4e414b65dcf52fa |
| dev_v94 (after) | 19 | 0 | d0eef7c3df5a834c | 0aad021a6bf1e069 |

The two lines dev_v93 passes are controls: a working old-voice fallback completes (P6), and a delivered existing warning gives no repeat after revival (C2). On dev_v93 two groups count as one failed line each because their API does not exist there.
**The test never executes a launcher that could start or stop SafeStep:** a script is run only after its source shows the non-starting option or the own-folder scoping. On dev_v93 those cases fail unexecuted.

Full run on dev_v94 (`tests/run_tests.sh`): **27 of 27 test files pass, 0 loaded another build, runner exit 0**, every log with provenance.

## Finding 1: entry points
- `start.sh` and `stop.sh` take the build from their own location (`realpath` of the script). Neither names another build, except the one documented rollback line in `stop.sh --restore-v75`.
- `start.sh --check` prints the build folder, the sha256 of the five main files, the exact supervisor command and the component commands, and **starts and stops nothing** (E4, E5). Its output for this build is in `evidence/start_check_dev_v94.txt`.
- `supervisor.py --dry-run` prints the component commands and creates no lock, log or state file (E6).
- `stop.sh` signals only processes whose command line is under this build's folder; a stand-in process of another build is left running (E7).
- A real start still stops other SafeStep builds first (they would hold the camera), by process pattern, and lists what it stopped.
- `tests/depth_replay.py` and `tests/main_harness.py` default to the build they sit in (E3).
- **61 inherited files and folders are moved to `historical/`** and are no longer executable: the v7.6c live-check scripts (which record frames), the RC's autostart unit and installer, helpers that act on v7.5, cross-version tests, tools with other builds' paths, and earlier documents and checksum lists. `historical/README.txt` says they are not this build's. **This build has no autostart.**
- After the move, the only reference to another build outside `historical/`, test files and build scripts is the rollback line (E1; dev_v93 had 82).

## Finding 2: fallback playback
The primary player and the old-voice fallback now go through one routine (`Speaker._watch`): the same playback limit, the same interruptions (mute, obstacle gone, a waiting warning after the protected part), one terminal status, and the player is terminated before the routine returns.
- P1 a stuck old-voice fallback is stopped at the limit and reported `failed:stuck`; P2 the queued warning then plays; P3 no player is left running.
- P4 a waiting warning takes over after the protected part during the fallback; P5 speech for an obstacle that has gone is cut; P6 control.

## Finding 3: coverage and the revival cache
- `baseline_delivery` now covers live identities **and those in the revival cache**, and clears the "restore to" copies kept for undelivered or unspoken warnings (C1, with the successful-delivery control C2).
- Each alert of the existing filter is a numbered delivery attempt. The number travels with the speech report and with the alert given to the hazard layer. A report about another attempt is ignored by the filter (C5) and by the layer (C3); the right attempt revokes (C4).

## Test changes
- `test_rc_integration` 5c read the RC's autostart file from the build root. The file is now under `historical/`; only the path changed, the assertion (muted, no `--hazard-speak`) did not.
- In my own new test, two fallback cases shared one results list, so a late report from one stand-in speaker reached the next case. Each case now has its own list. The "before" run in this package was made after that correction.

## Main loop on older saved frames (voice off, no camera)
700 frames, real `main()`, run directly from this build's harness: exit 0, no traceback, image saving reported off, 0 images written, 0 SafeStep processes left.
- **Extra urgent decisions: unresolved, and this run logged three** (P1 box [483,536,577,629] z 3.74; P3 [663,582,898,720] z 2.24; P6 [648,521,898,720] z 2.63). Earlier paced runs today logged two. The paced harness is not repeatable, so this may be run-to-run variation, or it may be an effect of this revision. **I have not determined which.** No association trace was made and no replay was started. A deterministic trace of this one short interval, v9.3 against v9.4, would answer it.

## Not fixed / not shown
- Everything listed as open in the v9.3 and v9.2 READMEs (now in `historical/docs/`) remains open: never run live; audibility; a valid-header but silent voice file plays as "completed"; reasoned limits untested with real audio; speech-worker liveness not in the heartbeat; pairing limits untested on real footage; known gaps P2b and N2; bottom-edge objects; far-background repeats; restart re-warnings; GPU stall; distance sensors.
- `start.sh` (a real start) was not executed, by instruction. Only `--check` was.
- `tools/` and several older helper scripts in `tests/` that name no other build were left in place; they were not reviewed for correctness.

## Package layout
- `v93_to_v94.patch`, `MOVED_TO_HISTORICAL.txt`
- `dev_v94/`: code, tests, `tests/make_v94.py`, `tests/test_review3_v94.py`, `tests/run_tests.sh`, `historical/`
- `evidence/`: `STATUS.txt`, `review3_before_dev_v93.log`, `review3_after_dev_v94.log`, `after/SUMMARY.txt` and one log per test file, `start_check_dev_v94.txt`, `main_loop_saved_frames_dev_v94.log`, `run_v94_all.sh` (the orchestration script, kept outside the build because it names dev_v93)
- No images, video, audio, model weights, transcripts or credentials.
