# SafeStep dev_v93: delivery fixes, for independent review (2026-11-15)

**Not validated. Nothing here shows the system is dependable, that a warning was audible, or that walking is safe.** All results are synthetic software checks with stand-in players (sleep / sh), plus one run of the real main loop on older saved frames with the voice off. `dev_v93` has never run on the live camera and none of its speech has been played. No sound was played and the camera stayed closed.

- Build: `~/safestep/dev_v93`, produced from `dev_v92` by `tests/make_v93.py` (rebuildable; every edit asserts its anchor). The same change as a unified diff: `v92_to_v93.patch`.
- Untouched: `proto_v75`, `rc_v90`, `dev_v91`, `dev_v92` (its hashes still equal the reviewed package: detect_demo `76ef7139...`, hazard_layer `dd16f20b...`).
- Announced-area suppression: off by default. New-layer speech: off unless `--hazard-speak`. No feature added.

## Exact build hashes (dev_v93)
| File | sha256 |
|---|---|
| detect_demo.py | ef2a3bbc1fbcc8e62ef9fc5dedd6f1d163cfbffdfeae3aaf75fa71086b524700 |
| hazard_layer.py | f4e414b65dcf52fa4dc1cc655d552b08eff34dfa4c4a3343cea8064fb5fe6ba1 |
| supervisor.py | 1bbc38e4a57872041f08cfce9fe11415beb36bf2ca77f71c5867616e3f147826 (unchanged from v9.2) |
| voice_cache.py | d44f6b4019fba64bc207e5b43723073ef7c4766a0f53d14559d8219cd30c580f (unchanged) |
| obstacle_proposals.py, prio_shadow.py, depth_est.py, buddy_link.py | unchanged (hashes in `evidence/after/SUMMARY.txt`) |

Every file of the build: `dev_v93/SHA256SUMS_v93.txt`.

## Focused results: `tests/test_delivery_v93.py`, same file against both builds
| Build | Lines passed | Lines failed | detect_demo sha256 (16) | hazard_layer sha256 (16) |
|---|---|---|---|---|
| dev_v92 (before) | 9 | 17 | 76ef71398eaa101b | dd16f20bd78fa7ff |
| dev_v93 (after) | 29 | 0 | ef2a3bbc1fbcc8e6 | f4e414b65dcf52fa |

On dev_v92 one group counts as a single failed line because its API does not exist there, hence 26 lines against 29.
The 9 lines dev_v92 passes: six controls (R1f completed is not repeated; R2d intentional interruption is a cut; R2f replacement after the protected part; R2g successful playback; R2i valid cached file; R3a standing existing warning gives no duplicate) and three it already handled (R1d and R1i: the layer undoes a failed status when given one; R1h: another obstacle warning could replace a stuck one).

Full run on dev_v93 (`tests/run_tests_v92.sh`): **26 of 26 test files pass, 0 loaded another build, 0 logs without provenance, runner exit status 0.** Three historical cross-version files are skipped on purpose. `test_regress_v82`: 13 pass, 2 documented gaps, 0 unexpected.

## Finding 1: launch failure, stuck speech
- A player that cannot be launched: reported `failed:launch`; the worker stays alive; the next warning plays (R1a-c). If it is the FILE player and the message is a warning, the old voice is tried first.
- Any other error while handling one item is caught, reported `failed:worker-error`, and the worker continues.
- A player that never exits is killed after 12 s (warnings) or 60 s (other speech) and reported `failed:stuck` (R1g-i).
- A pending warning with no final report for 15 s is treated as `failed:no-report`, in the hazard layer (R1e-f) and for the existing filter (wired in the main loop; `ObstacleFilter.overdue`).

## Finding 2: failure is not interruption; invalid audio
- Final statuses are now `completed`, `cut:<played>:<needed>` (only when the Speaker itself cancelled the playback), or `failed:<reason>`. A non-zero player exit that the Speaker did not cause is `failed:exit<rc>`; it is never delivered, whatever the elapsed time (R2a-c).
- A cut counts as played only when the protected part of the phrase was played: `needed` = the phrase's protection (1.3 s for obstacle warnings), plus 0.7 s when the "Warning," lead-in is spoken. An interruption at 1.1 s is not delivered (R2e); a replacement after the protected part is (R2f, which also prevents two warnings from cutting each other in turn).
  - Side effect: the protection of the lead-in phrases is 0.7 s longer than in v9.2, so that such a phrase cannot be replaced before its protected part.
- Cached audio is checked as a WAV (readable header, frames, 1-2 channels) before use, not just for existence. Invalid: a substitute, else the old voice, for warnings (R2h-i).
- If the file player fails while playing a warning, the warning is spoken again in the old voice and that result is reported (R2j). A status message is reported failed and is not said in the old voice (R2k).
- Wording: "delivered" in code and logs means **playback completed** (or its protected part). It does not mean heard.

## Finding 3: coverage across the two layers
- The hazard layer records which existing-filter track justified an inherited coverage (`cover_bid`).
- It is revoked when that track is still in view but no longer alerted (R3b), or when the main loop reports that warning as not delivered (R3c: `HazardShadow.baseline_delivery`). A revoked track is not re-covered until a new alert for it.
- Voice off: the inherited coverage is marked unspoken; when the voice returns and the object is still there, exactly one warning results across both layers, whichever layer gives it (R3e, R3f).
- Defect found by R3f in my first version: the layer warned at the instant of unmute and the existing filter re-alerted 0.4 s later (two warnings). The "let the existing filter speak first" timer (1.5 s) now restarts on revocation and at unmute. The first-round logs with that failure are kept in `evidence/first_round/`.

## Tooling
- The runner exits non-zero if any test fails, loads another build, or prints no provenance (R4a). In the first round it returned 1 because of the R3f failure.
- `_buildroot` prints provenance at exit for every test that imports it, and all 26 test files import it (R4b-c). All 26 logs in `evidence/after/` contain `PROVENANCE` lines.

## Test stand-in changed (expectation unchanged)
`test_audit_v92.py` V1d used a `.py` file as "a voice file that exists". Since v9.3 validates audio, the stand-in is now a real silent WAV. The expectation (a named warning without its own file uses the generic phrase in Buddy's voice) is unchanged.

## Main loop on older saved frames (voice off, no camera)
700 frames of `dev_v78/recordings/20261114-184631`, real `main()`: exit 0, no traceback, image saving reported off, 0 images written.
- **Extra urgent decision: still unresolved.** This run again logged two URGENT shadow decisions (P3 box [666,582,898,720] z 2.29; P4 box [647,524,899,720] z 2.69). Across three paced runs today the second one appeared 1.6 s, 5.9 s and 2.2 s after the first, so the paced harness is not repeatable. No association trace was made, and no replay batch was started. I do not claim an explanation.

## Not fixed / not shown
- Audibility at the speaker, and whether a cut phrase conveyed its essential words, cannot be established by software.
- A voice file with a valid WAV header but wrong or silent content plays as "completed".
- The limits introduced here (15 s pending, 12 s / 60 s playback, 0.7 s lead-in) are reasoned values, untested with real audio.
- The speech worker's liveness is not part of the heartbeat; the watchdog still watches the main loop only.
- If the existing filter re-arms an object on its own (it left and returned), the inherited coverage is revoked too; the hazard layer may then add a warning after its 1.5 s wait if the filter does not alert.
- Everything listed as open in `README_V92_REVIEW.md` remains open: never run live, pairing limits untested on real footage, known gaps P2b and N2, bottom-edge objects, far-background repeats, restart re-warnings, GPU stall, distance sensors.

## Package layout
- `v92_to_v93.patch`: unified diff of source and tests, dev_v92 -> dev_v93.
- `dev_v93/`: code, tests, `tests/make_v93.py`, `tests/test_delivery_v93.py`, runner.
- `evidence/`: `STATUS.txt`, `delivery_before_dev_v92.log`, `delivery_after_dev_v93.log`, `after/SUMMARY.txt` and one log per test file, `main_loop_saved_frames_dev_v93.log`, `first_round/` and `second_round/` (earlier results, superseded).
- No images, video, audio, model weights, transcripts or credentials.
