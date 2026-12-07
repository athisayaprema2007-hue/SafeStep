# SafeStep dev_v95: hazard-layer attempt numbers, region coverage tied to its delivery (2026-11-15)

**Not validated. Nothing here shows the system is dependable, that a warning is audible, or that walking is safe.** Results are synthetic software checks with silent stand-in players, one non-starting launch check, and one run of the real main loop on older saved frames with the voice off. `dev_v95` has never run on the live camera and none of its speech has been played. No launcher was started, the camera stayed closed, no sound was played.

- Build: `~/safestep/dev_v95`, produced from `dev_v94` by `tests/make_v95.py` (rebuildable; every edit asserts its anchor). The same change as a diff: `v94_to_v95.patch`.
- Untouched: `proto_v75`, `rc_v90`, `dev_v91` to `dev_v94` (reviewed v9.4 hashes unchanged: detect_demo `d0eef7c3...`, hazard_layer `0aad021a...`).
- Scope: the two findings of the v9.4 independent review only. No feature, no perception threshold, no change to when a warning is decided. Announced-area suppression off; new-layer speech off unless `--hazard-speak`.

## Exact build hashes (dev_v95)
| File | sha256 |
|---|---|
| detect_demo.py | 21a5d9a9942acebfe39cb6f6097b30ca709692293f2a3607205fe6b5df73ffc3 |
| hazard_layer.py | 47c6d03de534741e1be3fdc0424787f30333f3acd19b66b2ee30a65ad176692d |
| supervisor.py | 86256ae0e7f16257b5bf0175b2dc4f5878718c00416d46cdcba5c369dc9017d8 (unchanged) |
| voice_cache.py, obstacle_proposals.py, prio_shadow.py, depth_est.py, buddy_link.py | unchanged from v9.4 (hashes in `evidence/after/SUMMARY.txt`) |

Every file of the build: `dev_v95/SHA256SUMS_v95.txt`. Files changed besides the two above: `start.sh` (build name in a comment and in the log-folder name), `tests/run_tests.sh` (default output folder), `historical/README.txt` (build name); the v9.4 README and checksum list moved to `historical/docs/`.

## Reproduction first: the reviewer's three checks, unmodified
| Check | dev_v94 (before) | dev_v95 (after) |
|---|---|---|
| `check_hazard_attempts.py` | exit 1 (late old report case fails) | exit 0, both cases pass |
| `check_region_delivery.py` | exit 1 (failure after inheritance fails) | exit 0, all three pass |
| `check_hazard_speaker.py` (real Speaker, silent stand-ins) | exit 1 | exit 0 |

Logs: `evidence/before/`, `evidence/reviewer_checks_after/`; the scripts and their hashes: `evidence/review4_checks/`. They ran on the Jetson with `python3 -I` and an explicit `SAFESTEP_BUILD`; each log starts from the build path it loaded.

**These three scripts call `ack(track, status)` without an attempt number**, so on dev_v95 they exercise the fallback rule for number-less reports (below), not the numbered path the main loop uses. The numbered path is covered by my cases A1 to A8, A13 and A14.

## Focused results: `tests/test_review4_v95.py`, same file against both builds
| Build | Lines passed | Lines failed | detect_demo sha256 (16) | hazard_layer sha256 (16) |
|---|---|---|---|---|
| dev_v94 (before) | 10 | 15 | d0eef7c3df5a834c | 0aad021a6bf1e069 |
| dev_v95 (after) | 25 | 0 | 21a5d9a9942acebf | 47c6d03de534741e |

The 10 lines dev_v94 passes are controls or cases the old code already handled: A2, A8, A9, A10, A11, A15, G2, G3, G5, G8.

Full run on dev_v95 (`tests/run_tests.sh`): **28 of 28 test files pass, 0 loaded another build, runner exit 0**, every log with provenance. The 27 earlier files are unchanged.

## Finding 1: an earlier report settled a newer urgent attempt
- Every speech request of the hazard layer now has its own attempt number (`say_seq`). It is in the decision (`d["attempt"]`), and the main loop's callback passes it back: `hz.ack(track, status, attempt)`.
- Unsettled requests are kept by attempt number (`attempts`). `pending[track]` still points at the latest one. A report settles only the attempt it names; a report naming a settled or unknown attempt is logged and ignored (A6).
- The 15 s no-report limit applies per attempt, so a superseded first warning that never reports is closed as not delivered without touching the delivered urgent one (A7).
- If an earlier attempt fails while a newer one is in flight, the newer one takes over the earlier one's "restore to" state. Two failures in either order leave the hazard not warned, so it is decided again as a first warning (A4, A5).
- Urgent interruption is unchanged: the urgent decision comes on the same depth map whether the first warning is settled or not (A8), and with the real Speaker the urgent request still cuts the first (A13, A14).
- **Number-less reports** (older callers, the reviewer's checks): matched by content. `started`, `failed:launch` and `dropped` go to the track's oldest attempt that has not started; any other final report goes to its oldest started attempt. This is a best guess, not an identity: a failed old-voice fallback also reports `failed:launch` after its attempt started, and would be matched to the wrong attempt if a newer one were open. The main loop never uses this path.

## Finding 2: inherited region coverage survived the failure of its source
- A region added by this layer's warning now carries that warning's attempt number. A piece marked "covered by a region warned just before" records that number as its source while the source is unsettled.
- When the source attempt fails, the coverage is taken back on live identities (G1, G6), on identities in the revival cache (G4), and in the copies that could restore it: the track's own copy and the "restore to" state of the piece's own pending attempt (G7).
- A delivered source leaves the coverage standing, with no duplicate (G2, G5, G8).

## What went wrong during this work
- The first evidence run of dev_v95 had two faults of mine. My last edit to the new test file left a syntax error, so that file failed in the runner (27 pass, 1 fail). And my first rule for number-less reports (oldest unsettled attempt) broke the reviewer's own control case in which the first warning has started and never ends. Both were corrected, the build was rebuilt from dev_v94, and the whole sequence was run again. **All evidence in this package is from that second run.**
- One expectation in my new test was wrong by one step (G7 and G8 looked for a decision after step 63; a report handed over before step 63 is applied in step 63). The bound was corrected to "from step 63"; the control G8 uses the same bound.

## Main loop on older saved frames (voice off, no camera)
700 frames, real `main()`, run from this build's harness: exit 0, no traceback, image saving reported off, 0 images written, 0 SafeStep processes left.
- **Extra urgent decisions: still unexplained.** This run logged three (P3, P4, P1). The first, discarded evidence run of dev_v95 logged two; the only code difference between those two runs is the number-less report rule, which is not reached with the voice off. dev_v94 logged three, earlier builds two. That is what run-to-run variation of the paced harness would look like, but **I have not determined the cause** and these fixes are not claimed to explain it. No trace and no replay was made.

## Not fixed / not shown
- Coverage is still granted while the source warning is only pending. If the source never reports, a covered piece stays silent until the source's limit (up to 15 s) and is then released.
- After a source fails, the released piece and the source can each be warned (two warnings for what may be one thing, at least 1.5 s apart). G6 shows two pieces each getting a warning.
- Coverage from the existing filter (`baseline`, `baseline same place`) is handled by the v9.3/v9.4 code and was not changed. The "nearer than the obstruction warned at this bearing" comparison still reads the warned depth of other tracks, including one whose warning later fails; that can add an urgent decision, not remove a warning. Not changed.
- Everything listed as open in the v9.4, v9.3 and v9.2 READMEs (`historical/docs/`) remains open: never run live; audibility; a valid-header but silent voice file plays as "completed"; reasoned limits untested with real audio; speech-worker liveness not in the heartbeat; pairing limits untested on real footage; P2b and N2; bottom-edge objects; far-background repeats; restart re-warnings; GPU stall; distance sensors.
- `start.sh` (a real start) was not executed. Only `--check` was.

## Package layout
- `v94_to_v95.patch`
- `dev_v95/`: code, tests, `tests/make_v95.py`, `tests/test_review4_v95.py`, `tests/run_tests.sh`, `historical/`
- `evidence/`: `STATUS.txt`, `review4_before_dev_v94.log`, `review4_after_dev_v95.log`, `before/` and `reviewer_checks_after/` (the reviewer's checks on each build), `review4_checks/` (those scripts and their hashes), `after/SUMMARY.txt` and one log per test file, `start_check_dev_v95.txt`, `main_loop_saved_frames_dev_v95.log`, `run_v95_all.sh` (orchestration, kept outside the build because it names dev_v94)
- The Pico source `tof/pico_vl53l5cx/pico_vl53l5cx.ino` and `tof/build/SHA256SUMS` are included this time. The compiled firmware `tof/build/pico_vl53l5cx.ino.uf2` is a binary and is not; it is named in `PACKAGE_EXCLUDED.txt` and not listed in the package manifest.
- No images, video, audio, model weights, transcripts or credentials.
