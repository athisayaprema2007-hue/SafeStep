# SafeStep v9.1 DEV: Buddy as the single spoken interface (2026-11-15)

**Not validated. Not dependable for independent walking. It does not detect every hazard.**
Development branch: `~/safestep/dev_v91` on the Jetson, built from `rc_v90` by `tests/make_v91.py` (rebuild verified byte-identical). `rc_v90` (checksums verified) and v7.5 (4cab181a) are unchanged.

## Commands
| Purpose | Command |
|---|---|
| Start v9.1 DEV, voice muted, new-layer speech off | `~/safestep/dev_v91/start.sh --start-muted` |
| Same, new-layer speech on for that run only | add `--hazard-speak` |
| Stop | `~/safestep/dev_v91/stop.sh` |
| Back to the RC / v7.5 | `~/safestep/rc_v90/start.sh --start-muted` / `~/safestep/dev_v91/stop.sh --restore-v75` |
| Plain "Obstacle ahead" wording | pass `--no-location-wording` to `detect_demo.py` |

Voice toggles as before: `m` in the window, or `kill -USR1 <demo pid>`.

## What already satisfied the requirements (inspected, unchanged)
- **One voice, one queue.** Every SafeStep message already goes through the single `Speaker` queue in `detect_demo.py`: urgent (3) > warning (2) > status (1) > Buddy chat (0). Warnings and status are played from pre-rendered files in Buddy's Piper voice (`voice_cache.py`); Buddy's own replies use the same queue. The supervisor's "SafeStep restarting" is also Piper.
  - Exception: a phrase that is not yet rendered is spoken once in the old espeak voice (a warning never waits). All 408 fixed phrases of v9.1 are rendered now.
- **Naming only on evidence.** `spoken_text()` names an object only when one label holds at least 70 % of recent frames and its mean confidence passes its threshold; otherwise "Obstacle". Depth-layer hazards are never named.
- **Relevance.** Existing filter: walking corridor, base position, width share, persistence, camera-motion compensation. Depth layer: foot point inside the corridor, estimated height, upright shape, fresh depth only.
- **Tracking.** v9.0 RC identity (foot point + relative depth, revival, appearance, bearing urgency).
- **Metres** are never spoken; "path clear" does not exist as a message.

## What v9.1 adds
| ID | Change | Why (observed 2026-11-15) |
|---|---|---|
| S1 | Wording says where, never which way to move: "Obstacle ahead. Please pause." / "Obstacle on your left. Please pause." / "Possible chair on your right. Please pause." Position = the base centre's third of the corridor at that image row. | Requirement: location vs. instruction; no route can be established, so every obstacle warning asks to pause |
| G1 | `route_guidance.py`: movement suggestions are disabled behind an explicit gate (`CLEARANCE_VALIDATED = False`). It always returns "no suggestion" with the reason. | Body clearance needs metres; the depth scale failed the tape check. Unknown space is not clear space. |
| S2 | An interrupted status message is said again at most once per 30 s and never duplicated in the queue | "Camera working again" played 4 times in a row |
| S3 | The reason for quitting is logged (q / Esc in the window, or a signal) | The demo quit at 10:56:51 with no reason in the log |
| H1 | **Off by default.** A warned track that dropped out is revived for up to 120 s if the camera stayed still and its old region still looks the same. | Meant for the far door re-decided 8 times in 2.5 min. The replay showed no benefit (see below), so it never fires unless a test enables it. |
| H2 | A same-depth piece inside a region the layer itself warned in the last 10 s (camera still) is covered. A piece inside an existing-warning region, or at another depth, is still decided. | Hand / arm pieces: 5-6 warnings in 14 s. First version silenced genuinely new objects (2 old tests failed), so it was narrowed. |
| B1 | A warning cancels every queued Buddy message (chat and command replies). A Buddy message arriving while a warning plays or waits is dropped. Nothing resumes by itself; "repeat" replays the last answer. SafeStep's own status messages still play. | A queued second Buddy sentence played right after "Obstacle ahead" (11:10:56). Three older test checks that asserted "chat waits until the warning has finished" now fail by design and still need rewriting. |
| B2 | **Buddy's voice only.** No fallback to the old (espeak) voice while Buddy's voice is available. An obstacle warning without rendered audio plays the rendered generic "Obstacle ahead. Please pause." at once; other messages wait up to 6 s for rendering and are otherwise not spoken (logged). The old voice remains only if Buddy's voice engine is entirely unavailable. | Owner 12:40: the old voice was heard in the listening check (the test path added "Buddy,", so the text had no rendered audio) |
| H3 | A piece that reaches the top of the image and fills its height is not treated as a floor obstruction by the depth layer | A hand right in front of the lens |

## Feature table
"Demonstrated" means heard or measured on the device; tests alone are listed under "Tests".
| Capability | Implemented | Tests (synthetic / saved footage) | Demonstrated live | Remaining blocker |
|---|---|---|---|---|
| Detect unnamed obstructions in the route | yes (depth layer, from RC) | RC suites pass on v9.1 | RC live: bag, stool decided silently | Low / merged objects: the rolled garment in front of the bag was absorbed into the bag's region (no separate decision). Objects cut off by the image bottom are missed. Narrow objects never filmed. |
| Name only on evidence, else "obstacle" | yes | `test_naming` passes | RC live: a hand was named "cat" / "donut" by the detector in its log, but spoken as "Obstacle ahead" (naming rule held) | Detector labels are wrong on unusual views; the rule keeps them unspoken only while evidence is short |
| Relevance (position, depth uncertainty, movement, route) | partly | filter and layer suites | RC live | Depth is relative only; no movement prediction of other people beyond the detector's tracks |
| No suppression of new obstacles | yes (H2 narrowed) | identity I1-I14 all pass; regression 13 pass, 2 known gaps (same as RC) | not on v9.1 | Known gap P2b: an object placed against an already-warned one at similar depth is not separately warned |
| No constant repeats | partly: H2, S2 (H1 off) | `test_v91` H2a/H2b/H2d pass | not on v9.1 | **Repeats at static far structures are NOT fixed** (see "Targeted replay"). Restart still re-warns objects in view (memory is not kept across a restart). 60 s "not fully working" reminder unchanged. |
| All speech through Buddy's voice and queue | yes | `test_speaker`, `test_buddy_v74` pass | RC live: warnings cut Buddy and status within 8-35 ms of the decision | Queued Buddy command replies still play after a warning (only Buddy chat is dropped) |
| Location wording, pause request | yes (S1) | `test_v91` W1, W2 | **not yet heard** | Needs an announced listening check |
| Movement suggestions | deliberately disabled (G1) | `test_v91` G1 | n/a | Validated distance and a body-clearance check |
| Metres | disabled | | | Distance accuracy |
| ESP32 close-range fallback | yes, unchanged | `test_sensors`, `test_ports` | Feed connects; all four sensors read **unknown** (function unverified) | Hand test in front of each sensor |
| Supervisor, crash / freeze recovery | yes, unchanged | | RC live: crash 6.3 s, frozen-process stand-in 14.5 s, camera unplug recovered | Recovery from the real GPU stall not demonstrated |

## Local vision-language model: NOT measured, nothing installed
- Its speed, memory use, accuracy and suitability on this Jetson are **unknown**. Nothing was downloaded or run, so no figure for it exists.
- Known facts only: 7.6 GB RAM shared with the GPU; llama.cpp on the Jetson includes its multimodal library; no vision model is on disk.
- Whether one could run next to detection, depth and floor models without lowering the frame rate has to be measured, not assumed.
- Constraint that holds whatever a measurement shows: generated text must never issue warnings, declare a route clear or suggest movement.
- Downloading a model needs the owner's approval.

## Targeted replay (one question, saved footage only)
**Question:** on the 11:12-11:16 recording (static camera), the RC decided 10 times, 7 of them on the unchanged far end of the walkway. Does v9.1 stop that without losing first decisions?

| Build | Decisions 11:12:30-11:16:00 (deterministic replay) |
|---|---|
| RC (`rc_v90`) | 10 |
| v9.1, first H1 | 10 (identical: H1 never fired, it still required the foot-point gate) |
| v9.1, H1 without the foot gate | 11 |
| v9.1 as delivered (H1 off) | not re-run; the layer then differs from the RC only by H2 and H3, which did not fire in this section |

**Answer: no.** Cause found in the identity log: the far end holds a door, a dressing table and a wardrobe at similar relative depth (5.9-7.0), and the proposal step groups them differently every few seconds (boxes spanning x 526-738, 682-768, 583-766, 548-768, and a 60 px strip). Each grouping is a new obstruction to the layer. This needs a design decision on far background structures (for example a region-level memory of what was already announced, which risks silencing a new far obstacle). It was not attempted.

**Caveat:** this recording was meant for evaluation only. It informed the diagnosis above and one attempted fix, so it is no longer an independent check for the far-repeat question. The low-object result on it (rolled garment absorbed into the already-warned bag) is unaffected.

## Checks run on v9.1 (2026-11-15)
- `test_v91` (wording, pre-rendered phrases, guidance gate, H1a-c with the rule enabled, H2a/b/d, H3, S2 presence): all pass. S2 is checked by source inspection only, not by playing audio.
- RC suites on v9.1: hazard 16, identity I1-I14, appearance, RC integration, speaker, naming, filter 17/17, repeats, health, Buddy: all pass. Regression: 13 pass, 2 known gaps (P2b, N2), same as the RC.
- Real main loop on 700 older saved frames (no camera, no sound): ran, issued 2 existing warnings and 1 shadow decision through the new wording path without error, logged "QUIT: SIGTERM received", left no process behind.
- Live, 12:37-12:38: muted startup clean, 13.3-15.5 fps, no images saved. The phrase playback at 100 % was **invalid**: the sound-check path prefixed "Buddy,", so the phrases were not the rendered ones and the old voice was heard. The new phrases have still not been heard in Buddy's voice.
- `test_buddy_cancel_v91` (B1) and `test_voice_only_v91` (B2): pass, without sound.

## Bottom line
- **Runnable:** yes (`dev_v91`), muted by default like the RC.
- **Better than the RC:** wording (where + pause, never a direction), movement suggestions gated off explicitly, no chained status repeats, quit reasons logged, same-thing bursts from the depth layer covered, near-lens pieces ignored by the depth layer.
- **Not better:** repeats at static far structures; restart re-warnings; merged low objects; narrow objects untested; the existing warnings still fire on a hand near the lens.
- **Review demo:** `rc_v90` remains the tested build (live muted check passed). v9.1 can replace it only after one muted live run and an announced listening check of the new phrases.
