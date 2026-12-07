# SafeStep dev_v98: two findings of the live check of v9.7 (2026-11-15)

**Not validated. Nothing here shows the system is dependable, that a warning is audible, or that walking is safe.** `dev_v98` itself has never run on the live camera and none of its speech has been played. The findings come from a live check of `dev_v97`; the fixes are shown only with software checks: synthetic proposals, detections and timestamps, silent stand-in players (one older case uses the real file player on a file of digital silence), one non-starting launch check, and one run of the real main loop on older saved frames with the voice off.

- Build: `~/safestep/dev_v98`, produced from `dev_v97` by `tests/make_v98.py` (rebuildable; every edit asserts its anchor). The same change as a diff: `v97_to_v98.patch`.
- Untouched: `proto_v75`, `rc_v90`, `dev_v91` to `dev_v97` source files (reviewed v9.7 detect_demo `c19820c6...`, hazard_layer `47c6d03d...` unchanged). The live check left text run logs inside `dev_v97/logs`.
- Scope: one speech failure confirmed live, and one delay whose cause was found afterwards; the owner approved each ("Yes, fix it", "Yes, include it"). No feature, no perception threshold, no change to when a warning is decided while the voice is on.

## Exact build hashes (dev_v98)
| File | sha256 |
|---|---|
| detect_demo.py | 5a9e9ca92d92ad9871fd9d8f6273c6cbd533fa67b9383c94daa1fca579a0a757 |
| hazard_layer.py | ed1f6eb8ca5d77f625fd86c219d307fd750c9472864985bde2362519ac351c44 |
| supervisor.py | 86256ae0e7f16257b5bf0175b2dc4f5878718c00416d46cdcba5c369dc9017d8 (unchanged) |

Every file of the build: `dev_v98/SHA256SUMS_v98.txt`. No existing test file was changed.

## The live check of dev_v97 (evidence in `evidence/live_v97/`)
One session, four announced rounds at 100 % on the WILLEN speaker; the owner said "ready" before each. Every round started muted, with hazard speech on for the session only, no Buddy or microphone, no distance sensors, recording and snapshots off; each ended muted, with the build stopped, the camera free and 0 images written. `LIVE_CHECK_SUMMARY_v97.txt` is the single result summary; `round_*.txt` are the logs; `OWNER_LISTENING_REPORT.txt` holds the owner's words; `live97.sh` is the script.

| Round | By log | By the owner's ear |
|---|---|---|
| A complete sentences | both clips completed (2.09 s, 2.29 s) | "Yes, both complete" |
| A two queued warnings | not exercised (the second was decided after the first ended) | - |
| B mute stops a warning | cut after 1.21 s, reported `cut:1.21:1.30`, not delivered | not asked |
| B muted warning repeated after unmute | **not repeated in 15 s** | "No, not again" |
| C queued warnings in order | 4 times the later one waited 0.14 to 0.68 s and the earlier one completed | not reported |
| C urgent warning | decided and spoken twice, with the lead-in | not reported |
| C urgent interrupting another warning | not observed (nothing was playing at those moments) | - |
| D old-voice fallback (simulated: a stand-in `paplay` that exits 1 was first on PATH) | file player failed, old voice, one attempt, completed | "Yes, complete" |

Round D is a simulated audio-path failure, kept apart from the detection observations. Which warning belonged to which physical object is not established: no camera image was looked at or saved.

## Finding U: a hazard decided while muted was not spoken after unmute
- Live, round B: `reevaluate_after_unmute tracks 0`. The track of the muted warning had died one second before the unmute and was in the revival cache. It was revived 0.3 s later still marked `unspoken`, which counts as warned.
- Cause: `HazardShadow.set_speech` re-evaluated only live identities when the voice came back.
- Fix: it also covers identities in the revival cache. The log line now gives both counts (`tracks`, `in_revival_cache`).
- Possibly the same in round D (two decisions while muted, one re-evaluated, one warning). Not established.

## Finding M: mute counted as a failed delivery attempt (existing filter)
- Live, round B: the existing filter's warning for an object still in the path came 10.4 s after unmute.
- Cause, found by reading the code and the log: `ObstacleFilter.undo_alert` counted every undone alert towards "3 undelivered attempts, then wait 10 s". Three withdrawals of that alert were all caused by the voice being off: re-evaluation at the first unmute, the queue cleared by mute (`dropped:cleared`), re-evaluation at the second unmute.
- Fix: a withdrawal reported while the voice is off does not count and sets no wait. The main loop passes the voice state with every speech report; `reevaluate_unspoken` marks its withdrawals the same way. Real playback failures count as before.

## Focused results, each file against both builds
| Test file | dev_v97 (before) | dev_v98 (after) |
|---|---|---|
| `test_unmute_v98.py` (6 cases, hazard layer only) | 4 pass, 2 fail (U1, U2) | 6 pass, 0 fail |
| `test_backoff_v98.py` (5 cases, real `ObstacleFilter`) | 2 pass, 3 fail (M1, M3, M5) | 5 pass, 0 fail |

- U2 replays the live sequence: warning cut by mute after 1.21 s, decided again unspoken while muted, track in the cache at unmute, back 0.4 s later. U3 to U6 are controls and pass on both builds, including "a delivered warning is not repeated" (U6).
- M1 replays the live sequence; on dev_v97 the next alert comes after 10.04 s. M2 (three real failures still wait about 10 s) and M4 (a delivered warning is not repeated) are controls. M5 is a source check that the main loop passes the voice state.
- `test_backoff_v98.py` imports `detect_demo.py` and therefore needs the Jetson's Python packages. `test_unmute_v98.py` needs only `hazard_layer.py` and NumPy.

Regression: the v9.7 reviewer's four checks, unmodified, all exit 0 on dev_v98 (`evidence/reviewer_checks_v98/`). Full run (`tests/run_tests.sh`): **32 of 32 test files pass, 0 loaded another build, runner exit 0**, every log with provenance. The 30 earlier files are unchanged.

## Main loop on older saved frames (voice off, no camera)
700 frames, real `main()`: exit 0, no traceback, image saving reported off, 0 images written, 0 SafeStep processes left. Three urgent decisions were logged (P1, P3, P6). **The varying count is still unexplained.**

## Not fixed / not shown
- **dev_v98 has not been heard.** Whether a muted warning now returns after unmute on the real system is not shown.
- **Hazard layer, same kind of rule, not changed:** it also waits 10 s before a new decision for a track after three undelivered attempts, and a warning cut by mute counts as one. By reading the code, three mid-warning mutes of the same track would trigger it. Not observed live; reported to the owner, not changed.
- **Seen live, not changed:** "Voice on." is cut after 0.03 s when a warning follows at once and is repeated about 4 s later.
- **Not observed live on any build:** an urgent warning interrupting a playing warning; two urgent warnings in a row; three or more queued warnings; Buddy; the distance sensors (ESP32 unplugged).
- **Detection and tracking side, seen live, not addressed here:** the left object got no decision in round B; "Obstacle on your right" six times in 50 s while an object and the owner moved; a still object warned again after 41 s as a new identity; proposal tracks of still objects die and revive every 1 to 2 s.
- The owner's ear report for round C is missing.
- Everything listed as open in the v9.7 and earlier READMEs (`historical/docs/`) remains open.
- `start.sh` of dev_v98 (a real start) was not executed. Only `--check` was.

## Package layout
- `v97_to_v98.patch`, `PACKAGE_EXCLUDED.txt`
- `dev_v98/`: code, tests, `tests/make_v98.py`, `tests/test_unmute_v98.py`, `tests/test_backoff_v98.py`, `historical/`
- `evidence/`: `STATUS.txt`, the four before/after logs, `reviewer_checks_v98/`, `review7_checks/` (the reviewer's scripts and their hashes), `after/SUMMARY.txt` and one log per test file, `start_check_dev_v98.txt`, `main_loop_saved_frames_dev_v98.log`, `run_v98_all.sh`, `live_v97/`
- The ZIP also holds two empty folder entries (`dev_v98/logs/`, `dev_v98/recordings/`).
- No images, video, audio, model weights, transcripts or credentials. The compiled Pico firmware is not included.
