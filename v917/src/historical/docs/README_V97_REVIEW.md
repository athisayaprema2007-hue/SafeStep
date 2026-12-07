# SafeStep dev_v97: a playing obstacle warning is finished before an equal-priority one (2026-11-15)

**Not validated. Nothing here shows the system is dependable, that a warning is audible, or that walking is safe.** `dev_v97` has never run on the live camera and none of its speech has been played. Results are software checks with silent stand-in players (one older case uses the real file player on a file of digital silence), one non-starting launch check, and one run of the real main loop on older saved frames with the voice off.

- Build: `~/safestep/dev_v97`, produced from `dev_v96` by `tests/make_v97.py` (rebuildable; every edit asserts its anchor). The same change as a diff: `v96_to_v97.patch`.
- Untouched: `proto_v75`, `rc_v90`, `dev_v91` to `dev_v96` (reviewed v9.6 detect_demo `404b575c...` unchanged).
- Scope: one queue-policy change, decided by the owner on 2026-11-15 after the v9.6 review ("Yes, let it finish"). No feature, no perception threshold, no change to when a warning is decided. Announced-area suppression off; new-layer speech off unless `--hazard-speak`.

## Exact build hashes (dev_v97)
| File | sha256 |
|---|---|
| detect_demo.py | c19820c61f394802488deebb56786f893885a607d84877c5e88615a397b00bb4 |
| hazard_layer.py | 47c6d03de534741e1be3fdc0424787f30333f3acd19b66b2ee30a65ad176692d (unchanged) |
| supervisor.py | 86256ae0e7f16257b5bf0175b2dc4f5878718c00416d46cdcba5c369dc9017d8 (unchanged) |

Every file of the build: `dev_v97/SHA256SUMS_v97.txt`.

## The change (all in `Speaker`, `detect_demo.py`)
- **Q1, `say()`:** an equal-priority obstacle warning no longer cancels a playing obstacle warning. Before, it did once the playing one's protected 1.3 s were over. It still interrupts an equal-priority message that is not an obstacle warning (no protected part).
- **Q2, `_watch()`:** a waiting warning of equal priority no longer takes over when the protected part ends. A waiting message of higher priority still does.
- **Q3, queue:** the time an obstacle warning spent waiting behind a playing obstacle warning does not count towards its staleness limit (allowance capped at 4 s). Without this, a warning that waited for the sentence to end would be dropped as stale after 1.5 s. The pre-start validity check is unchanged: a waiting warning whose obstruction has gone is dropped and reported.
- **Unchanged:** mute and a higher-priority (urgent) warning end a playback at once; the playback limit; the delivery rule; who-ended-it status (v9.6); finish despite track dropout (v9.6).
- **Consequence:** two warnings of the same priority, also two urgent ones, are said one after the other, each to its end. The second starts up to one clip length later than before (clips are about 2.0 to 2.3 s; an urgent one has a spoken lead-in as well).

## Focused results: `tests/test_policy_v97.py`, same file against both builds
| Build | Lines passed | Lines failed | detect_demo sha256 (16) |
|---|---|---|---|
| dev_v96 (before) | 6 | 3 | 404b575c36e4fa3f |
| dev_v97 (after) | 9 | 0 | c19820c61f394802 |

There are 9 cases (Q1 to Q9). dev_v96 fails Q1, Q2 (second warning arriving before and after the old protected interval) and Q8 (three warnings in a row). The stand-in clip lasts 2.28 s and exits 0 when stopped, like the real player.
- Q3: the second warning waited about 2 s, longer than the 1.5 s staleness limit, and is spoken. **Q3 also passes on dev_v96**, because there the first was cut at 1.3 s and the second never waited that long; it is not a before/after case.
- Q4: a waiting warning whose obstruction has gone is reported `dropped`, never played. Q5: urgent still interrupts at once. Q6: mute. Q7: stuck player stopped at the limit, the waiting warning then starts. Q9: an obstacle warning still interrupts an unprotected equal-priority message.
- Q8: the third of three warnings waits through two sentences. It may be spoken or reported `dropped:stale`; either way it gets exactly one final report. A `dropped` report is not delivered, so both layers decide that hazard again.

The v9.6 reviewer's checks, unmodified (`evidence/review6_checks/`):
| Check | dev_v96 | dev_v97 |
|---|---|---|
| `check_equal_priority.py`, second arrives at 0.30 s | first `cut:1.30:1.30`, sentence not completed | first `completed` at 2.36 s |
| `check_equal_priority.py`, second arrives at 1.55 s | first `cut:1.60:1.30`, sentence not completed | first `completed` at 2.36 s |
| attempts, region delivery, Speaker (numbered) | (reviewed) | all exit 0 |

Full run (`tests/run_tests.sh`): **30 of 30 test files pass, 0 loaded another build, runner exit 0**, every log with provenance.

## Test expectations changed, and why
Three older cases asserted the takeover that the owner changed. Each keeps its scenario; only the expected outcome follows the new policy, with a comment in the test. The edits are in `make_v97.py` and in the patch.
| Case | Old expectation | New expectation |
|---|---|---|
| `test_live_v96.py` S4 | replaced after the protected part: `cut`, played >= needed | not replaced: `completed` (wait raised from 3 s to 5 s, the stand-in lasts 3 s) |
| `test_review3_v94.py` P4 | during the fallback a waiting warning takes over: `cut` | fallback plays to its end, then the waiting warning plays (fallback stand-in changed from never-ending to 2 s, so it can end) |
| `test_delivery_v93.py` R2f | replaced after the protected part: `cut`, counts as played | not replaced: `completed`, counts as played, still one decision |

One further failure was a defect in my first version of Q3, not an outdated test: `test_speaker.py` "stale message dropped" failed because the staleness allowance applied to every warning-priority message. I narrowed the code to obstacle warnings (those with a protected part) and left that test unchanged. The other 26 earlier test files are unchanged.

## Main loop on older saved frames (voice off, no camera)
700 frames, real `main()`: exit 0, no traceback, image saving reported off, 0 images written, 0 SafeStep processes left. Three urgent decisions were logged (P1, P3, P7). **The varying count is still unexplained**; nothing here is claimed to explain it.

## Not fixed / not shown
- Never heard: nothing of dev_v97 has been played. Whether the full sentences are audible and complete on the speaker is not shown.
- A second warning now starts later. How much later on real scenes, and whether that matters, is not measured.
- With several warnings in a row, the third and later ones can be dropped as stale and decided again; the repetition rate on real scenes is not known.
- Seen live on v9.5 and not changed: "Voice on." is cut by a warning and repeated afterwards.
- A decision made while muted has no attempt number (its `dropped:muted` report goes through the best-guess rule for number-less reports). Not changed.
- Not run live on any build: an existing-filter warning in the listening session, urgent interruption, old-voice fallback, Buddy. The owner's report of what was heard in the v9.5 rounds is still missing.
- Everything listed as open in the v9.6 and earlier READMEs (`historical/docs/`) remains open.
- `start.sh` of dev_v97 (a real start) was not executed. Only `--check` was.

## Package layout
- `v96_to_v97.patch`, `PACKAGE_EXCLUDED.txt`
- `dev_v97/`: code, tests, `tests/make_v97.py`, `tests/test_policy_v97.py`, `historical/`
- `evidence/`: `STATUS.txt`, `policy_cases_before_dev_v96.log`, `policy_cases_after_dev_v97.log`, `reviewer_checks_v96_before/`, `reviewer_checks_v97/`, `review6_checks/` (the reviewer's scripts and their hashes), `after/SUMMARY.txt` and one log per test file, `start_check_dev_v97.txt`, `main_loop_saved_frames_dev_v97.log`, `run_v97_all.sh`
- The ZIP also holds two empty folder entries (`dev_v97/logs/`, `dev_v97/recordings/`).
- No images, video, audio, model weights, transcripts or credentials. The compiled Pico firmware is not included.
