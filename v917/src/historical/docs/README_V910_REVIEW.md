# SafeStep dev_v910 (v9.10): a player that already exited keeps its own result when mute follows (2026-11-15)

**Not validated. Nothing here shows the system is dependable, that a warning is audible, or that walking is safe.** `dev_v910` has never run on the live camera and none of its speech has been played. Results are software checks: the real `Speaker` and `ObstacleFilter` with silent stand-in player processes and synthetic detections (one older case uses the real file player on a file of digital silence), one non-starting launch check, and one run of the real main loop on older saved frames with the voice off.

- Build: `~/safestep/dev_v910`, produced from `dev_v99` by `tests/make_v910.py` (rebuildable; every edit asserts its anchor). The same change as a diff: `v99_to_v910.patch`.
- Untouched: `proto_v75`, `rc_v90`, `dev_v91` to `dev_v99` source files (reviewed v9.9 detect_demo `4fd6cd9f...` unchanged). The live recheck left text run logs in `dev_v99/logs`.
- Scope: the one finding of the v9.9 independent review (P1: an already-failed player can be recorded as delivered). No perception change, no change to when a warning is decided or how it is queued, no replay batch. No existing test file was changed.

## Exact build hashes (dev_v910)
| File | sha256 |
|---|---|
| detect_demo.py | 25f87d4857c11d2a78d1fe01d13c5651f10a6c36a7084c585713b636577dd931 |
| hazard_layer.py | ed1f6eb8ca5d77f625fd86c219d307fd750c9472864985bde2362519ac351c44 (unchanged) |
| supervisor.py | 86256ae0e7f16257b5bf0175b2dc4f5878718c00416d46cdcba5c369dc9017d8 (unchanged) |

Every file of the build: `dev_v910/SHA256SUMS_v910.txt`.

## Reproduction first
The reviewer's `check_exit_before_mute.py`, unmodified, on dev_v99 on the Jetson: exit 1; the two controls pass and the two failure-ordering cases fail, as in the review (`evidence/before/`).

## The change (two places in `Speaker`, `detect_demo.py`)
- **`_cancel_current(why)`** used to record the reason before looking at the player. It now records a cancellation only inside the lock, only when the player is still running, and **for that process object** (`cut_proc`, `cut_why`). A player that has already exited was not ended by the call, so nothing is recorded for it.
- **`_watch`** used to call an end "ours" when a global cancel counter had moved or the voice was muted at that later moment. It now calls it a cut only if `cut_proc` is the process it is watching, or if the thread itself has to stop a player that is still running (voice off or shutting down). Otherwise the player's own exit decides: exit 0 gives `completed`, an error gives `failed:exit...`, whatever the mute state is afterwards.
- The cancel counter is kept but no longer classifies anything.
- Unchanged: a running player that is cancelled and exits 0 (the real file player) is still a cut with its reason; urgent interruption; queue clearing; fallback; attempt numbers; the report format; the delivery rule; the filter.

## Focused results: `tests/test_exit_order_v910.py` (9 cases), same file against both builds
| Build | Lines passed | Lines failed | detect_demo sha256 (16) |
|---|---|---|---|
| dev_v99 (before) | 5 | 4 | 4fd6cd9f7b787621 |
| dev_v910 (after) | 9 | 0 | 25f87d4857c11d2a |

The method is the reviewer's: real silent player processes, the playback thread's `_watch` held at a test barrier so the order "player exits, then mute or interruption, then the exit is collected" is certain, the original `_watch` run afterwards, the real filter reading the report.
- X1, X2: the reviewer's two controls (a failure without mute stays failed and counts once; mute stops a running player, `cut ... mute`, no failure counted).
- X3, X4: the reviewer's two failing cases (already failed early, then mute; already failed after the protected 1.3 s, then mute). On dev_v99: `cut:0.22:1.30:mute` and `cut:1.47:1.30:mute`, the latter counted as **delivered**. On dev_v910 both stay `failed:exit1` and the filter undoes the alert.
- X5 (new): a short clip had already ended by itself with exit 0, then mute. On dev_v99 it became `cut:0.47:1.30:mute` and was **not** counted as delivered although it had played completely. On dev_v910: `completed`, delivered.
- X6 (new): already failed, then an urgent warning arrives. On dev_v99: `cut ... interrupt`. On dev_v910: still failed.
- X7, X8: a running player that exits 0 when stopped is still `cut ... mute` and `cut ... interrupt`. X9: a cancel recorded for one playback does not carry over to the next one's own failure.
- dev_v99 fails X3 to X6.

## The reviewer's checks on dev_v910, all unmodified
| Check | Result |
|---|---|
| `check_exit_before_mute.py` | exit 0: 4 pass (it exits 1 on dev_v99) |
| `check_report_timing_with_reason.py` | exit 0: 4 pass |
| `check_hazard_attempts.py` | exit 0: 2 pass |
| `check_region_delivery.py` | exit 0: 3 pass |
| `check_equal_priority.py` | exit 0: 3 pass |

Full run (`tests/run_tests.sh`): **34 of 34 test files pass, 0 loaded another build, runner exit 0**, every log with provenance. The 33 earlier files are unchanged.

## Main loop on older saved frames (voice off, no camera)
700 frames, real `main()`: exit 0, no traceback, image saving reported off, 0 images written, 0 SafeStep processes left. Three urgent decisions were logged (two on dev_v99). **The varying count is still unexplained.**

## Not fixed / not shown
- **dev_v910 has not been heard.** A short live unmute recheck is prepared (`evidence/live_v910_prepared/live910.sh`) and has not been run; it waits for the owner's "ready".
- **A window of microseconds remains by construction:** the cancel looks at the player and then signals it. A player that exits by itself with an error between those two steps is recorded as cut. I know of no way to close this without the operating system; it is not tested.
- This ordering was reproduced only with a test barrier. How often it happens on the Jetson is not measured, and no live occurrence is known.
- **Seen in the dev_v99 live recheck, not changed:** a warning returning after unmute was spoken as urgent because the "nearer at this bearing" rule read the depth of another obstruction's decision that had been made while muted and never spoken. The exact revival-cache path and the existing filter's back-off were not exercised live.
- The hazard layer's own counter (three undelivered attempts, a mute cut counts) is unchanged. The `stop` reason is not exempt.
- Everything listed as open in the v9.9 and earlier READMEs (`historical/docs/`) remains open: urgent interruption of a playing warning never observed live; "Voice on." cut by an immediate warning and repeated; third-of-three queued warnings can go stale; detection misses, identity flicker and repeats; metric distance; sensors.
- `start.sh` of dev_v910 (a real start) was not executed. Only `--check` was.

## Package layout
- `v99_to_v910.patch`, `PACKAGE_EXCLUDED.txt`
- `dev_v910/`: code, tests, `tests/make_v910.py`, `tests/test_exit_order_v910.py`, `historical/`
- `evidence/`: `STATUS.txt`, `exit_order_cases_before_dev_v99.log`, `exit_order_cases_after_dev_v910.log`, `before/` (the reviewer's check on dev_v99), `reviewer_checks_v910/`, `review9_checks/` (the reviewer's scripts and their hashes), `after/SUMMARY.txt` and one log per test file, `start_check_dev_v910.txt`, `main_loop_saved_frames_dev_v910.log`, `run_v910_all.sh`, `live_v910_prepared/live910.sh`, `live_v99/` (the live unmute recheck of dev_v99 with the owner's report)
- The ZIP also holds two empty folder entries (`dev_v910/logs/`, `dev_v910/recordings/`).
- No images, video, audio, model weights, transcripts or credentials. The compiled Pico firmware is not included.
