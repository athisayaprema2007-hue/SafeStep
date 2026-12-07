# SafeStep dev_v913 (v9.13) review package, 2026-11-22

**Not validated. SafeStep is not dependable and must not be relied on for walking.** `dev_v913` has never run on the live camera, microphone or speaker. No feature is marked complete because its software cases pass; every agreed feature stays in scope. Fewer warnings is not treated as success by itself: each change below is checked for the first warning it must keep.

- Build: `~/safestep/dev_v913`, from `dev_v912` by `tests/make_v913.py` (rebuildable; every edit asserts its anchor). Diff: `v912_to_v913.patch`.
- Exact code tested: detect_demo `d2dd71ee9ab19f2c9579012ae748767167d246ef64a1ccce7b9a76efb7be02b0`, hazard_layer `e0a9829f7d30c8f915f9352f5708d73cc9f0fab0ffc9d43da56b1830ee6f09b9`, obstacle_proposals `016c93d4...74843c`, supervisor `25c0ee43...eef69b`, voice_cache `0aa3c9c5...e1bc94` (`evidence/HASHES_dev_v913.txt`, `dev_v913/SHA256SUMS_v913.txt`).
- `dev_v912` and older builds are unchanged. **`dev_v913` was rebuilt once after its first report**: the first v9.13 build (hazard_layer `9a8970f3...456992`) is kept on the Jetson as `dev_v913a` for comparison; its `hazard_layer.py` is in `evidence/first_v913_build/`.
- This package covers v9.11, v9.12 and v9.13, none of which was reviewed before: `STATUS_V911.md` and `STATUS_V912_ADDENDUM.md` are in `evidence/earlier_status/`. The patch is v9.12 to v9.13 only.

## What the live session of 2026-11-22 found (on dev_v912; `evidence/live_session_20261122/`)
Owner present, "ready" before each round, 100 % volume, recording and snapshots off. Still scene, sensors and water probe, a voice-guided moving-object round. One camera picture was looked at once and deleted; nothing was saved.
- Scene: the camera looks along a floor strip; the TV stand is its left side, the bed its right side; a dressing table, door and wardrobe stand at the far end; a rug and a cable lie on the floor near the camera.
- Seven findings came out of it; they are the rows of the table below.

## The seven findings
| # | Finding | Change in v9.13 | First warnings kept? (software) | Not shown |
|---|---|---|---|---|
| 1 | Started sensor and existing-filter warnings cut off (live: 1.1-1.5 s of 2.3 s) | C1: they finish once started. Mute, urgent interruption, explicit stop, the playback limit and the pre-start drop are kept. | C1a-C1h | Heard complete live |
| 2 | An alert that was never spoken silenced a hazard-layer warning (live 18:33) | C2: an unspoken alert is removed from the layer's recent-alert list | C2a spoken; C2b a delivered alert still covers | The live case again |
| 3 | A status sentence held an obstacle warning until it expired (live 18:52: 3.97 s) | C3: a waiting obstacle warning takes over from a playing message that is not an obstacle warning | C3a, C3b under 1 s (dev_v912: `dropped:stale` at 3.96 s); C3c, C3d | Live |
| 4 | Repeats while something moves | C4: fragments of a warned identity (see "Fragment rule") | C4a-C4h | Most of the repeats (see the trace) |
| 5 | Route-edge rule gave the side furniture a warning in some rounds only | C5: an edge piece is classified from the median coverage of the last 3 s; threshold unchanged | C5b protruding corner warned once; C5c-e central, blocking, moving-in objects as before; C5a furniture at 20 % stays out | Consistency on the real scene |
| 6 | Urgency from another object's distance | C6: the "nearer than another obstruction at this bearing" rule gives an ordinary first warning; urgent only when the same identity is clearly nearer than when it was warned | C6a warned (not urgent); C6b same object nearer: urgent | See "Unresolved: approach urgency after identity loss" |
| 7 | Low hazards, the cable | **None** | - | **Open, failing** |

## Fragment rule: fragmentation and a genuinely new adjacent object
The first v9.13 build treated every piece inside a warned identity's extent, at its depth and not lower, as a fragment. That also swallowed a genuinely new object placed against the warned one. Both cases are now reproduced side by side (`tests/test_v913.py`, group C4):
| Case | dev_v912 | first v9.13 (`dev_v913a`) | dev_v913 |
|---|---|---|---|
| C4a a warned object is hidden and two fragments of it are seen: no second warning | **second warning** | ok | ok |
| C4b the same with one fragment, seen for 15 s | ok | ok | ok |
| C4g a new object stands against the warned one while that one is still seen whole: it gets its own first warning | ok | **no warning** | ok |
| C4h both in one run: no extra warning for the fragment, one for the new object | ok | **no warning for the new object** | ok |
| C4c nearer / C4d standing lower / C4e elsewhere: a new object, warned | ok | ok | ok |
| C4f the first decision was only made while muted: its fragment is warned | ok | ok | ok |
How: a piece is a fragment only if the warned identity is **not seen whole** on that depth map (its own piece covers at least 60 % of the extent it had when warned). If it is seen whole, an extra piece inside it is something added, and keeps its first warning. Only an identity whose current warning was **delivered** has fragments.
**Remaining gap, stated plainly:** while the warned object is partly hidden, a new object inside its extent, at its depth and not standing lower, cannot be told from a fragment and gets no warning of its own. And when the depth layer merges the new object and the old one into one outline, there is no separate piece to warn about (the older gap P2b).

## Where identities first break: today's moving round, by physical object
`evidence/TRACE_round_G_by_object.txt` (round of 2026-11-22 19:11 only; 314 depth maps, 78 s; results from older recordings are kept apart in `evidence/measure_*.txt`). Which piece is which object is **inferred** from the detector label logged with the piece, its depth and its place; it is an estimate, not ground truth.
- 22 identities were created. **13 broke at association** (the object was proposed on the maps before, but its piece was not joined to the identity it had: other outline, foot point or depth), **2 at proposal generation** (the depth layer had dropped the object), 7 were first identities. **Warning memory** then turned the new identities into warnings.
- Live (dev_v912, both layers), per object:
| Object | Identities | First hazard-layer warning after first proposal | Hazard-layer warnings (repeats) | Urgent | Existing-filter alerts |
|---|---|---|---|---|---|
| Far furniture | 8 | 21.6 s (it was decided while muted; spoken at unmute) | 4 (3) | 0 | - |
| Owner (person) | 6 | 2.1 s | 2 (1) | 1, compared with the far furniture: false basis | "person" |
| Handbag | 4 | 6.5 s | 1 (0) | 1, compared with the far furniture: basis false, the bag was approaching | "suitcase", "handbag" (spoken as "Obstacle") |
| Bed side | 2 | 8.8 s | 1 (0) | 0 | floor region |
| TV stand side | 1 | no warning | 0 | 0 | - |
- The same round's proposals through each build's hazard layer (`evidence/TRACE_round_G_replay_*.txt`; the existing filter is **not** in the replay, so the owner's body, which the filter handles live, counts against the hazard layer here):
| Object | dev_v912 warnings (repeats), urgent | dev_v913 warnings (repeats), urgent | First warning kept? |
|---|---|---|---|
| Far furniture | 3 (2), 1 | 1 (0), 0 | yes, +0.5 s on both |
| Owner (person) | 7 (6), 5 | 7 (6), 0 | yes, +0.5 s on both |
| Handbag | 1 (0), 1 | 2 (1), 1 | yes: +9.1 s -> +8.9 s after first proposal |
| Bed side | 1 (0), 1 | 0 | **not in the replay**: the piece attributed to the bed is the owner moving in front of it on most maps; attribution unreliable here |
- **Reading:** C4 and C6 remove the far furniture's repeats and the false urgency. They do **not** reduce the repeats on a moving person, and the handbag gets one more warning. The 8.9 s between the handbag's first proposal and its first hazard-layer warning is a **delay that is not addressed**.

## Measured together, older recordings kept separate
`tests/measure_v913.py`, replay of the logged proposals of nine still rounds of 2026-11-15, one still and two moving rounds (hazard layer only):
| Measure | dev_v912 | dev_v913 | Requirement |
|---|---|---|---|
| Still rounds with a bearing decided twice | 2 of 9 | 1 of 9 | 0 |
| Left side furniture decided (still rounds) | 8 of 9 | 1 of 9 | the same way in every round of a scene |
| Identity deaths in still scenes | 179 in 11.3 min | 179 in 11.3 min | about 1 per minute |
| Moving rounds: decisions / urgent | 20 / 10 | 15 / 2 | fewer repeats **without losing a first warning** |
Stability did not improve. The v9.12 floor-plane change cannot be replayed from these logs.

## Unresolved: approach urgency after identity loss
With C6, an object that is walked up to and whose identity breaks on the way gets a second **ordinary** warning, not an urgent one. Two older cases asserted the urgent one (`test_identity_v82.py` I13, `test_area_v91.py` A5); their expectation is now "warned again, not urgent", with a comment. **This is explicitly not solved.** It needs identity continuity during an approach, which the trace shows breaking at association.

## Route outline
A confirmed geometric mismatch: a fixed shape in the picture, wider than the real strip (it takes in the TV stand's corner and about the right third of the picture where the bed is). It explains the existing filter's "Obstacle on your right" for the bed and the TV stand sitting at the threshold. It does not explain tracks dying, repeats while moving, cut-off warnings, the silenced track or the late first warning. **Not changed in this build.** Whether warning about the far furniture at the end of the strip is useful now is not established.

## Low hazards and the cable (finding 7): open
By reading the code, three separate limits each exclude a cable: the depth layer keeps only points at least 0.10 of the camera height above the fitted floor; a floor-region candidate needs 12 label pixels and floor support; both layers discard any box lower than 8 % of the picture (58 px). No evidence exists that any layer sees the cable, so nothing was tuned. It is not dismissed as harmless and no synthetic example is offered as proof.

## Software results
- `tests/test_v913.py` (29 cases): dev_v912 20 pass / 9 fail; first v9.13 build 27 / 2 (C4g, C4h); **dev_v913 29 / 0**.
- `tests/run_tests.sh`: **37 of 37 test files pass** on dev_v913, runner exit 0, 0 modules from another build.
- Expectations changed, scenario unchanged in each, all commented in the tests: `test_live_v96.py` K7 (C1 adds two callers), `test_identity_v82.py` I13 and `test_area_v91.py` A5 (C6), `test_v911.py` N2 (C6) and L1 (now an INFO line: the left object is side furniture). `requirements_open_v911.py`, which demanded a warning for the TV stand in every round, is set aside in `historical/tests`.
- `start.sh --check`: exit 0. Main loop on older saved frames, voice off: exit 0, 0 images. Its decisions are now logged "new" where earlier builds logged "urgent ... nearer than the obstruction warned at this bearing": the "extra urgent decisions" noted since v9.4 were that rule.
- No full replay batch was run. One minute of the saved evaluation recording was replayed for v9.12 (`evidence/earlier_status/`).

## The prepared session (not run; `evidence/session_prepared/`)
`session913.sh`: one consolidated voice-guided session, about 6 minutes, instructions in Buddy's voice (texts in `GUIDE_TEXTS.txt`; the audio clips are not in this package).
- **Phase 1, Buddy not started, so nothing can open the microphone:** still scene; handbag in, nearer, away; **close-range sensor checks** (each sensor at 10 cm, the front one also at 20 cm; the feed log gives the millimetres); water probe held in for 25 s.
- **Phase 2, the build restarted with Buddy:** Buddy by button events, microphone closed; then Buddy by voice, **the only section in which the microphone is opened** (three push-to-talk recordings, each after "Listening."). By reading `buddy/buddy.py`, the microphone is opened only inside its push-to-talk routine; the script logs any recording process at marked moments so this can be checked.
- Camera, sound and microphone wait for the owner's "ready".

## Unresolved requirements
Low hazards and the cable. Small low objects detected steadily (v9.12 change unproven live). Stable tracking. Repeats while people or objects move. Delay between an object's first proposal and its first warning. Approach urgency after identity loss. A new object against a partly hidden warned one. Route outline matching the real walking space. Distance in metres and body clearance. Buddy end to end. "Voice on." cut by an immediate warning.

## Package layout
- `README_V913_REVIEW.md`, `v912_to_v913.patch`, `PACKAGE_EXCLUDED.txt`
- `dev_v913/`: code, tests (`make_v913.py`, `test_v913.py`, `measure_v913.py`), `historical/`
- `evidence/`: `STATUS.txt`, `HASHES_dev_v913.txt`, `test_v913_before_dev_v912.log`, `test_v913_after_dev_v913.log`, `test_v913_on_first_v913_build_dev_v913a.log`, `first_v913_build/hazard_layer.py`, `measure_dev_v912.txt`, `measure_dev_v913.txt`, `trace_objects.py`, `TRACE_round_G_by_object.txt`, `TRACE_round_G_replay_dev_v912.txt`, `TRACE_round_G_replay_dev_v913.txt`, `after/` (one log per test file), `start_check_dev_v913.txt`, `main_loop_saved_frames_dev_v913.log`, `run_v913_all.sh`, `live_session_20261122/` (round logs and notes with the owner's reports), `live_logs_20261122/` (the depth-layer, identity and hazard logs of today's three camera rounds: boxes and numbers only), `earlier_status/`, `session_prepared/`
- No images, video, audio, model weights, transcripts or credentials. The compiled Pico firmware is not included.
