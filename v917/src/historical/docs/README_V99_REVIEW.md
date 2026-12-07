# SafeStep dev_v99: the reason a playback was ended travels with its report (2026-11-15)

**Not validated. Nothing here shows the system is dependable, that a warning is audible, or that walking is safe.** `dev_v99` has never run on the live camera and none of its speech has been played. Results are software checks: the real `ObstacleFilter` and `Speaker` with synthetic detections, timestamps and silent stand-in players (one older case uses the real file player on a file of digital silence), one non-starting launch check, and one run of the real main loop on older saved frames with the voice off.

- Build: `~/safestep/dev_v99`, produced from `dev_v98` by `tests/make_v99.py` (rebuildable; every edit asserts its anchor). The same change as a diff: `v98_to_v99.patch`.
- Untouched: `proto_v75`, `rc_v90`, `dev_v91` to `dev_v98` (reviewed v9.8 detect_demo `5a9e9ca9...` unchanged).
- Scope: the one finding of the v9.8 independent review (P2: the current mute state was used as the cause of a past result). No perception change, no change to when a warning is decided or how it is queued, no replay batch.

## Exact build hashes (dev_v99)
| File | sha256 |
|---|---|
| detect_demo.py | 4fd6cd9f7b787621d0ea460e2cd79de621cf36810d9c35aec42e6a04d33469b5 |
| hazard_layer.py | ed1f6eb8ca5d77f625fd86c219d307fd750c9472864985bde2362519ac351c44 (unchanged) |
| supervisor.py | 86256ae0e7f16257b5bf0175b2dc4f5878718c00416d46cdcba5c369dc9017d8 (unchanged) |

Every file of the build: `dev_v99/SHA256SUMS_v99.txt`.

## Reproduction first
The reviewer's `check_report_timing.py`, unmodified, on dev_v98 on the Jetson: exit 1, the same two cases fail as in the review (`evidence/before/`).

## The change (all in `detect_demo.py`)
- **The Speaker records why, when it happens.** `_cancel_current(why)` and `_clear(why)` take the reason from their caller: `mute` (toggle_mute), `shutdown` (close), `interrupt` (a higher-priority message in `say()`), `invalid` (obstruction gone), `replaced` (a waiting higher-priority warning), `stop_chat`, `stop` (the stop key or signal). The reason is stored for the playback it ends and is cleared where each playback's cancel counter is taken, so it belongs to one playback. If the playback thread itself notices the voice is off before a cancel call arrives, it notes `mute` or `shutdown` at that moment.
- **The reason is in the report of that attempt.** `cut:<played>:<needed>:<why>` and `dropped:cleared:<why>`. The attempt number already travels with the report; nothing about attempts changed. `completed`, `failed:...`, `dropped:muted`, the played and needed fields and the delivery rule are unchanged. Both layers read only the first three fields of a cut report, as before.
- **The filter reads the reason from the report.** `ObstacleFilter.voice_off_report(status)` exempts a withdrawal from the "3 undelivered attempts, then wait 10 s" count only when the report says `mute` (or `disabled`). The main loop's delivery call no longer looks at the speaker's state.
- A cut report without a reason (the older format) is not exempt. Cuts for other reasons (`interrupt`, `invalid`, `replaced`, `stop`) count as they did before v9.8.

## Focused results: `tests/test_reason_v99.py` (16 cases), same file against both builds
| Build | Lines passed | Lines failed | detect_demo sha256 (16) |
|---|---|---|---|
| dev_v98 (before) | 8 | 8 | 5a9e9ca92d92ad98 |
| dev_v99 (after) | 16 | 0 | 4fd6cd9f7b787621 |

- T1 to T4 are the reviewer's four delayed-report cases, run the same way (the real filter and the real main-loop delivery expression taken from the source by AST, with the speaker's state at reading time set explicitly), with the mute reports carrying the reason. dev_v98 fails T2 and T4, the same two the reviewer found.
- T5: a queued warning cleared by mute, read after the voice is back, gives no back-off (fails on dev_v98). T6: three cuts by an urgent interruption still count. T7: a cut without a reason is not exempt. T8: muted after the protected part is delivered and not alerted again.
- W1 to W8 use the real Speaker with stand-ins that exit 0 when stopped. W1: muted 0.3 s into a warning and unmuted at once, the report still says `mute`. W2: that real report, read with the voice on, gives no back-off. W3: `interrupt`. W4: `dropped:cleared:mute`. W5: the first three fields are unchanged. W6: a clip that ends by itself is `completed`. W7 and W8: a genuine player failure is `failed`, also when the voice is muted right afterwards, and it still counts when read while muted. dev_v98 fails W1 to W4 and W8.

## The reviewer's own check on dev_v99
| Version of `check_report_timing.py` | dev_v98 | dev_v99 |
|---|---|---|
| Unmodified (its mute reports are `cut:0.30:1.30`, with no reason) | exit 1: cases 2 and 4 fail | **exit 1: cases 1 and 2 fail** |
| Same file, only the two mute status strings changed to `cut:0.30:1.30:mute` (`evidence/review8_checks/with_reason.diff`) | exit 1: cases 2 and 4 fail | exit 0: all four pass |

**The unmodified script does not pass on dev_v99, and that is by construction:** its synthetic mute reports carry no reason, because v9.8 had none to carry, and dev_v99 does not exempt a cut whose cause it cannot read. The real Speaker of dev_v99 never produces a cut without a reason (W1, W3, W5). The two genuine-failure cases pass unmodified. I did not make reason-less cuts exempt to obtain a pass.

The reviewer's attempt-number and region-coverage checks, unmodified, exit 0 on dev_v99.

Full run (`tests/run_tests.sh`): **33 of 33 test files pass, 0 loaded another build, runner exit 0**, every log with provenance.

## Test expectation changed, and why
- `test_backoff_v98.py` M5 asserted that the main loop passes the speaker's current state with each report. That is the mechanism the review found wrong. M5 now asserts that the delivery call does not read the speaker's state. M1 to M4 (behaviour) are unchanged and pass. The other 31 earlier test files are unchanged.

## Main loop on older saved frames (voice off, no camera)
700 frames, real `main()`: exit 0, no traceback, image saving reported off, 0 images written, 0 SafeStep processes left. Two urgent decisions were logged this time (three on dev_v98). **The varying count is still unexplained.**

## Not fixed / not shown
- **dev_v99 has not been heard.** The live unmute recheck is prepared (`evidence/live_v99_prepared/live99.sh`) and has not been run; it waits for the owner's "ready".
- The `stop` reason (the stop key or signal) is not exempt. Whether a deliberate stop should count as a failed attempt is a policy question that was not asked.
- The hazard layer's own counter is unchanged: a warning cut by mute counts as one undelivered attempt there, and three give a 10 s wait before a new decision for that track. It now receives the reason in the report but does not use it. Disclosed in v9.8; not observed live.
- Everything listed as open in the v9.8 and earlier READMEs (`historical/docs/`) remains open, including: urgent interruption of a playing warning never observed live; "Voice on." cut by an immediate warning and repeated; third-of-three queued warnings can go stale; the detection and tracking observations of the v9.7 live check; the owner's ear report for round C.
- `start.sh` of dev_v99 (a real start) was not executed. Only `--check` was.

## Package layout
- `v98_to_v99.patch`, `PACKAGE_EXCLUDED.txt`
- `dev_v99/`: code, tests, `tests/make_v99.py`, `tests/test_reason_v99.py`, `historical/`
- `evidence/`: `STATUS.txt`, `reason_cases_before_dev_v98.log`, `reason_cases_after_dev_v99.log`, `before/` (the reviewer's check on dev_v98), `reviewer_checks_v99/`, `review8_checks/` (the reviewer's scripts, the with-reason copy, the diff, hashes), `after/SUMMARY.txt` and one log per test file, `start_check_dev_v99.txt`, `main_loop_saved_frames_dev_v99.log`, `run_v99_all.sh`, `live_v99_prepared/live99.sh`
- The ZIP also holds two empty folder entries (`dev_v99/logs/`, `dev_v99/recordings/`).
- No images, video, audio, model weights, transcripts or credentials. The compiled Pico firmware is not included.
