# SafeStep dev_v92: audit fixes, for independent review (2026-11-15)

**Not validated. Nothing here shows the system is dependable.** Every result below is a synthetic software check, plus one run of the real main loop on older saved frames. `dev_v92` has never run on the live camera, and none of its spoken paths has been heard.

- Build: `~/safestep/dev_v92` on the Jetson, produced from `dev_v91` by `tests/make_v92.py` (rebuildable; every edit asserts its anchor).
- Untouched: `proto_v75`, `rc_v90` (packaged checksums re-verified), `dev_v91`.
- Announced-area suppression: **off by default**. New-layer speech: **off unless `--hazard-speak`**.
- No camera capture, no sound and no model download were involved. The three urgent phrases were rendered to files only.

## What was tested, and with which files
`tests/run_tests_v92.sh` runs every test file with one build root; each prints the path and sha256 of every SafeStep module it loaded and exits non-zero on a failed check (3 if anything came from another build).

| File (dev_v92) | sha256 |
|---|---|
| detect_demo.py | 76ef71398eaa101b22d67265ca7f6fae7116282fc8fce88693e34873b1b3096f |
| hazard_layer.py | dd16f20bd78fa7ff9d4726a96d53d99cf02cecdc805c90c0a1b60121a59f4c02 |
| supervisor.py | 1bbc38e4a57872041f08cfce9fe11415beb36bf2ca77f71c5867616e3f147826 |
| voice_cache.py | d44f6b4019fba64bc207e5b43723073ef7c4766a0f53d14559d8219cd30c580f |
| obstacle_proposals.py, prio_shadow.py, depth_est.py, buddy_link.py | unchanged from dev_v91 (hashes in `evidence/after/SUMMARY.txt`) |

## Before / after (same test file, `tests/test_audit_v92.py`, run against each build)
| Build | Cases passed | Cases failed | detect_demo sha256 (16) | hazard_layer sha256 (16) |
|---|---|---|---|---|
| rc_v90 (before) | 5 | 26 | 8b3e6989dd097b81 | 743db665381a116f |
| dev_v91 (before) | 7 | 26 | a8a74425a126eec5 | 6472a77023b837a5 |
| dev_v92 (after) | 49 | 0 | 76ef71398eaa101b | dd16f20bd78fa7ff |

The cases that pass on the old builds are the controls (for example "one object with a jittering bottom edge is still one warning"). Some groups count as one failed case on an old build because the API they need does not exist there.

Full run on dev_v92: **25 of 25 test files pass, 0 loaded another build**; 3 historical cross-version files are skipped on purpose (`test_v76`, `test_ports`, `test_regress_v80`). `test_regress_v82`: 13 pass, 2 documented gaps (P2b, N2), 0 unexpected.

## Changes
| ID | Change | Regression cases |
|---|---|---|
| F1 | Identity gate uses the foot point in x and y. "Part of a live track" and "merged view" also require shared height (the gate fix alone left a second path open). | F1a-c |
| F2 | Area suppression off by default. Image-change measure: mean absolute difference per 24 px block and per colour channel at half resolution. Memory erased by the camera's net excursion as well as summed movement. | F2a-e, `test_area_v91` (enables the rule) |
| F3 | Muted supervisor is silent in failed mode. The demo's last heartbeat counts after it exits, so a late mute survives a restart. | F3a-d |
| F4 | `--snapshots` empty by default in the demo; explicit default-off option in the supervisor; start-up log states the image-saving state. | F4a-c |
| F5 | New layer: a decision is "pending" until the speech queue reports. Dropped or cut before 1.0 s restores "not warned". Decided while muted is "unspoken"; at unmute only hazards still present are evaluated again. | F5a-i |
| F6 | URGENT hazard decisions use the urgent priority. Three lead-in phrases rendered. | F6a-b |
| F7 | One build root for every test (`tests/_buildroot.py`), provenance, failing exit status. 10 files had pointed at `dev_v76`; 14 never returned a failing status. | F7a-c |
| V1 | Buddy's voice normally. A warning (obstacle or system failure) with no usable voice file is spoken at once: a Buddy-voice substitute if one exists, otherwise the old voice, logged as "FALLBACK". Warnings never wait. Status messages wait for Buddy's voice and are not said in the old one. | V1a-e |
| D1 | Existing warnings: an alert not delivered is undone (track no longer alerted, place memory removed) and the object is alerted again while present. Alerted while the voice was off: re-evaluated at unmute only if still in the path. After 3 undelivered attempts for one object, a 10 s pause. | D1a-f |
| S1 | Identity revival also counts the camera's net excursion since the track ended. | S1a-c |
| P1 | Depth map paired with the floor labels captured nearest to it; rejected for proposals if more than 0.15 s apart or the camera moved more than 8 px between them. | P1a-e |
| L1 | Stages "hazard" (the layer's own time) and "read2hazard" (frame read to end of hazard decisions) logged every 2 s. "read2decision" is the existing filter's figure only. | L1 |

## Defects found in my own new code by these cases (fixed before this package)
1. First F5/D1 version: the filter's track objects use `__slots__`, so recording an undelivered alert raised an error. In the live loop this would have stopped the demo at the first undelivered alert.
2. First V1 version: a Buddy-voice substitute whose file was not usable caused the warning to be dropped.
3. `test_v75` still exited 0 with failing checks after the first F7 pass.

## Test expectations changed (each only where the owner's instruction establishes the behaviour)
| Test | Was | Now | Basis |
|---|---|---|---|
| `test_speaker` 2 | chat plays after the warning | chat arriving during a warning is dropped; the warning plays, uninterrupted | owner 2026-11-15: Buddy replies must not play automatically after a warning |
| `test_speaker` 4 | a chat message dropped by queue overflow | warning kept, no chat left queued | same |
| `test_buddy_v74` 4j | drop logged as "chat_dropped" | either drop event | same; "no chat remains queued" kept |
| `test_v75` 7f | waiting status sentence later spoken in the old voice | not spoken in the old voice; warning still within 300 ms and first | owner 2026-11-15: old voice only for obstacle and system-failure warnings |
| `test_area_v91` | rule on by default | test switches the rule on; expectations unchanged | owner: keep area suppression disabled |
| `test_regress_v82` | any failing case counted as a "known gap" | only P2b and N2 may fail | audit F7 |

Kept: warnings actually play, start within 300 ms, are never delayed by Buddy or by a waiting status message.

## Main loop on older saved frames (no camera, no sound)
700 frames of `dev_v78/recordings/20261114-184631`, real `main()`, `--no-voice`: exit 0, no traceback, "image saving: snapshots OFF; frame recording OFF", 0 images written, 199 depth maps all paired with floor labels (no rejection logged; the camera is static in this clip), stages logged: `read2decision` about 51-53 ms, `hazard` 0.2 ms, `read2hazard` about 52-54 ms.
- These are per-frame loop times. They are **not** the time from an object appearing to a warning: that also includes depth-map age (up to 0.6 s), proposal computation (median 53 ms) and confirmation over several depth maps.
- The layer logged 2 URGENT shadow decisions on these frames; dev_v91's run on the same frames logged 1. Not investigated. It is consistent with the stricter identity gate separating two boxes, but that is not verified.

## Not fixed / not shown
- Never run live: frame rate with pairing and delivery reports, pairing rejections while the camera moves, real audio delivery reports (the tests use a stand-in player), urgent priority as heard.
- A voice file that exists but is corrupt would play as silence and be reported "completed". Not detected.
- The pairing limits (0.15 s, 8 px) and the delivery limit (1.0 s) are new values chosen by reasoning, untested on real footage. While walking fast, pairing may reject many depth maps; the layer then reports "unavailable" and the existing warnings carry on.
- The hazard layer still treats an object as covered when the existing filter alerted it; if that alert is later undone, the layer's mark is not undone.
- Known gaps unchanged: an object placed directly against an already-warned one (P2b), a flickering narrow fragment (N2), objects cut off by the bottom of the image, repeats at far background structures, restart re-warnings.
- Recovery from the GPU stall: still not demonstrated. Distance sensors: still read unknown.
- Metres and "path clear" remain disabled; movement suggestions remain gated off.

## Smallest live checks still needed (not done; owner's decision)
1. Muted, about 5 minutes: starts, holds frame rate, log shows image saving off and no image files appear, pairing counts while the camera is still and while it is moved, one restart stays muted.
2. Announced listening check: one existing warning and one new-layer warning are heard and reported "completed"; an URGENT decision interrupts; one deliberately removed voice file triggers the logged old-voice fallback.

## Package layout
- `dev_v92/`: code, tests, build script (`tests/make_v92.py`), runner (`tests/run_tests_v92.sh`).
- `evidence/`: `audit_before_final_rc_v90.log`, `audit_before_final_dev_v91.log`, `after/SUMMARY.txt`, `after/*.log` (one per test file, with provenance), `main_loop_saved_frames_dev_v92.log`, and the earlier before-logs.
- No images, video, audio, model weights, transcripts or credentials.
