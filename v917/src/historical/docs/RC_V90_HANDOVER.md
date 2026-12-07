# SafeStep v9.0 RC: overnight release candidate (2026-11-15)

**Not validated for independent walking.** v7.5 (proto_v75, detect_demo 4cab181a) is unchanged and is the rollback. The new depth-geometry hazard layer stays SILENT by default. Live camera capture was switched off at about 01:10 at the owner's request; everything after that used older saved footage only.

## Commands (Jetson)
| Action | Command |
|---|---|
| Start RC, voice muted, new layer silent | `~/safestep/rc_v90/start.sh --start-muted` |
| Start RC without Buddy or sensors | `~/safestep/rc_v90/start.sh --start-muted --no-buddy --no-sensors` |
| Also speak the new layer (only after an announced listening check) | add `--hazard-speak` |
| Stop RC | `~/safestep/rc_v90/stop.sh` |
| Stop RC and go back to v7.5 (muted) | `~/safestep/rc_v90/stop.sh --restore-v75` |
| v7.5 directly | `~/safestep/proto_v75/start.sh --start-muted` / `~/safestep/proto_v75/stop.sh` |
| Autostart for the RC (PREPARED, not installed) | `~/safestep/rc_v90/autostart/install_rc90.sh` (add `--enable` only by owner decision); undo `uninstall_rc90.sh` |

## Perception identity: confirmed causes found and fixed tonight (short saved segments, development footage)
Each fix has a regression case in `rc_v90/tests/test_identity_v82.py` (synthetic, I1-I11).
| # | Confirmed cause (identity log evidence) | Fix | Test |
|---|---|---|---|
| 1 | Identity defined by box overlap; a changing outline looked like a new object (v8.1 "grew" on blob flicker) | identity = camera-compensated FOOT point + relative depth; merged views and parts recognised; no growth alerts | I1, I2 |
| 2 | Place memory (box overlap) gave the bag the stool's warning across a camera fall (bag 56 s late) | warning memory lives on the track identity only; revival only at the same foot/depth, <= 10 s, camera nearly still | I3, I4, I5 |
| 3 | Merged blob assigned to one track overwrote its depth | merged views detected first (spans >= 2 tracks, covers >= 70 % of each, depth matches none) | I2b, I2c |
| 4 | A person walking beside the stool took over the stool's track (gate = half the width) | gate on the median of the last 5 foot points / depths; gate 0.35 x width | I7 |
| 5 | Person stood beside the bag; when they left, the revealed bag inherited the person's track and "warned" state | a track that was a person's body (detector person box, piece >= half its height) does not continue onto a non-person piece; "part of" only for comparable sizes | I8, I9 |
| 6 | For one frame the stool's box overlapped the warned person -> stool marked "covered" forever | a filter warning is inherited only through a link stable for >= 10 frames, or a same-size match (IoU >= 0.3) at the warning | I10 |
| 7 | Tracks died during frames when the layer could not look (camera moving), then could not be revived -> repeated warnings | death after 4 consecutive FRESH depth maps without the object (10 s hard cap), not wall time | I11 |

| 8 | Walking up to an obstruction broke its identity (the layer cannot look while the camera moves), so the approach came out as a repeat NEW and not URGENT (walk: 0 URGENT) | warning memory, not identity: a NEW at the same bearing as a warned obstruction (live or ended <= 10 s ago) that is clearly nearer is announced as URGENT. It can only turn a NEW into an URGENT, never silence | I13 |
| 9 | After a camera turn, the dressing table came back as a new identity and was re-warned | appearance revival reuses the filter's v7.2 re-identification (HSV histogram, correlation >= 0.85) plus depth within 30 % and comparable size | I14a-c |
| 10 | Filter warning and NEW about the same object seconds apart (when the link fails) | a filter warning <= 5 s ago at the same place with a comparable box covers the NEW; a large old region never covers a small new object | I12a-b |

**Method finding (confirmed 03:20): the paced (`--realtime`) replays are NOT repeatable.** Depth maps and proposals arrive on their own threads, so frame-to-map timing differs between runs, and identity decisions differ with it. A change that cannot affect a clip (the people rule on the walk, which has no people) changed its URGENT count 3 -> 0 between two runs. **Single paced runs therefore cannot separate a fix from noise.** A deterministic `--sync` mode was added to the replay tool (each depth map's proposals are waited for). Two runs gave identical hazard decisions. A/B comparisons below use `--sync`; paced runs are used only for timing and staleness.

**Tried and reverted (recorded so it is not retried blindly):** widening the identity gate with time unseen, and gating depth on the last sample instead of the median, restored the walk's URGENTs but regressed the segments (stool 22 s; bag in the final scene missed). Wider gates let old identities absorb new objects.

**Narrow hazards:** one geometric rule replaced the blanket 25 %-width rejection. In path = the filter's rule, OR the base centre lies in the central 60 % of the corridor, whatever the width. Synthetic pole / post / narrow box are warned; corridor-edge strips are not. **Unresolved:** it cannot tell a far pole from a door-frame edge at the end of the walkway, and no real narrow object has been filmed.

## Feature table
"Saved footage" = offline or paced replays of development recordings. "Live" = the real camera, and only before about 01:10 on 2026-11-15 (live capture was off afterwards at the owner's request).
| Feature | Implemented | Verified on saved footage / tests | Verified live | Unresolved |
|---|---|---|---|---|
| Obstacle warnings (YOLO + floor model, v7.6c logic) | yes, unchanged | baseline warnings identical with / without the new layer in every replay | yes (v7.6c dev live check 2026-11-13; dev line tonight) | not validated for walking |
| Depth-geometry obstacle proposals (class-independent) | yes | bag / stool / pillow found; no proposals on open floor / flat litter | yes (v7.9 / v8.0, 2026-11-14 22:56-23:04) | small trip hazards untested; height threshold is an estimated fraction, not cm |
| Perception identity (foot point + depth, merges / splits / revival) | yes | 11 synthetic identity cases + short segments (final RC, deterministic): bag / stool first warnings 4.6-6.2 s (slower than deterministic v8.0); one strict-scorer NONE where the window was labelled late; the bottom-edge object missed | not tested live (capture off) | identity is not carried across large camera moves (re-warn instead) |
| Hazard layer decisions NEW / URGENT, one record with filter tracks | yes | see results below | shadow only, v8.0 smoke test | growth alerts disabled; duplicates with filter warnings still occur |
| Narrow hazards | central-zone rule | synthetic pole / post / box warned | no | far pole vs door-frame edge not distinguishable; no real narrow object filmed |
| Speech for the new layer | `--hazard-speak` (default OFF) | integration test: opt-in only; queued phrase dropped when the obstruction is gone; one speech gap across sources | **no** (needs an announced listening check) | |
| Relative-depth prioritisation | NEW decisions nearest-first; filter contests logged (shadow) | yes | no | metres disabled (tape check failed) |
| Never "path clear" | yes | no such decision kind; Buddy's scene answer says "doesn't mean the way is clear" | | |
| Buddy (voice commands, scene, repeat, status, natural voice) | yes, unchanged from v7.5 + hazard objects in its state | Buddy test suite all passed on the RC (simulated); scene answer includes unnamed hazards | v7.5 checks 2026-11-13 | not re-checked live tonight |
| Urgent warnings interrupt Buddy | yes (unchanged) | Buddy test 4a: 57 ms (simulated) | v7.5 check 2026-11-13 | |
| Camera-health monitoring, supervisor restart / hang watchdog | yes (unchanged) | v7.5 tests | v7.5 batched check 2026-11-13 (crash restart, frozen-process proxy, WILLEN reconnect) | RC live 2026-11-15: crash restart 6.3 s, frozen-process proxy 14.5 s, camera unplug recovered without restart; recovery from the unexplained GPU fence stall NOT demonstrated |
| ESP32 close-range sensors | yes (feed with the USB-id port fix) | `test_ports` / `test_sensors` | **ESP32 NOT on USB tonight** (its USB-serial chip does not enumerate) | cable / port: physical check |
| WILLEN audio, 80 %, A2DP | yes | | A2DP restored 2026-11-14 22:43 (bluetoothd restart) | |
| Autostart | prepared (`rc_v90/autostart`), not installed | unit file verified with systemd-analyze | | owner decision to enable |

## Review / demo sequence (working features; about 10 minutes, seated, voice muted until step 6)
1. `~/safestep/rc_v90/start.sh --start-muted --no-sensors`. The TV shows the camera view with magenta "P" boxes (depth-geometry obstructions) and the line "hazard layer: ok" or the reason it is unavailable.
2. Put the handbag in the walkway. A magenta box appears within about 1-6 s. `~/safestep/rc_v90/logs/hazard_*.jsonl` shows a "would say (new)" entry; the terminal shows "hazard shadow WOULD SAY".
3. Stand in front of the bag for about 3 s, then step away. The bag gets its own "would say" entry (the revealed-object fix), not your old one.
4. Press **d** (scene). Buddy answers from the current state, for example "something I can't name ahead", never a distance and never "clear". Press **r** (repeat) and **i** (status).
5. Cover the lens for 3 s. The status and the overlay report the camera problem, and the layer goes "unavailable" (no decisions on stale depth).
6. Only if you want to listen (announced, WILLEN 80 %): press **m** to unmute. Existing warnings speak. The new layer stays silent unless restarted with `--hazard-speak`.
7. `~/safestep/rc_v90/stop.sh --restore-v75` returns to v7.5, muted.

## Minimal batched physical checks still required (one session, seated, not walking)
1. **ESP32:** reconnect with a known-good data cable in a different USB port. Confirm it enumerates (`ls /dev/ttyUSB*`) and that the RC status reports the sensors. Its own buzzer: one test.
2. **RC live run, muted, about 11 min: `bash ~/safestep/checks/rc90_live_check.sh`** in a terminal on the Jetson. It needs a typed "yes" before the camera opens, never passes `--hazard-speak` (aborts if it ever appears), and saves no images (`--snapshots=`, no `--record`). It measures startup, 2 x 3 min steady fps, crash restart (kill -9), a frozen-process proxy (kill -STOP; **not** a GPU-stall test), and a camera unplug/replug that you do when prompted. It ends with the RC stopped and the camera closed, and writes a text summary to `~/safestep/checks/results_*.txt`. **Run 2026-11-15 09:27-09:36: all steps passed (results in the live table below).**
3. **Announced listening check of `--hazard-speak`** at WILLEN 80 %: one NEW warning (bag placed), one existing warning, a Buddy reply interrupted by a warning. Judge clarity and whether duplicates are heard.
4. **Independent evaluation placements** (footage not used for tuning, recorded with `--check-log`): a narrow object (a broom or pole) in the middle of the walkway; a low object (a shoe); two objects side by side at similar depth; an object placed while the camera is still and another after a re-aim. Score afterwards, never tune on it.
5. Camera mount: fix it so it cannot slip (it fell twice on 2026-11-14).

## Results (development footage; the thresholds were set on this same footage, so these are NOT an independent evaluation)

### Baseline (existing) warnings: preserved
Every replay of every clip reproduced the baseline warning count: 13 / 6 / 24 / 2 / 10 / 2 on the six development clips, and 9 / 1 / 3 / 1 on the four short segments. A deterministic equality run (v8.0, pillow clip) gave identical times and boxes with and without the new layer. When depth or proposals are unavailable the layer makes no decision and the baseline carries on.

### First-warning delay: exact definition (corrected 2026-11-15 09:15)
Computed by `tests/seg_score.py` (physical-object section) and `tests/ab_score.py`, on replays of saved recordings:
1. **Ground truth.** For each object, a reviewer looked at saved frames and labelled one or more scene windows `[start, end]`, each with the object's box in that scene. `start` is the first recorded frame time at which the object was judged visible. It is a reviewer judgement and can be off by about 1 s (the S3 final-scene bag window starts about 1 s late).
2. **Matching decision.** A hazard-layer **NEW or URGENT** decision (shadow; never spoken) whose recording timestamp `t` satisfies `start - 0.5 s <= t <= end` for one of the object's windows, and whose box matches that window's box: box areas within a factor of 3, and IoU >= 0.3 or at least 60 % of either box inside the other.
3. **Delay** = `t` of the earliest matching decision **minus `start` of the object's earliest window in the segment**. A "physical object" is counted once per segment. A later decision about the same object in any scene of that segment counts as a repeat, not as a new first warning. **NONE** = no matching decision.
4. **Not included:** the existing (baseline) warnings, which are scored separately and are unchanged; processing time, since `t` is the frame's recording time (in `--sync` mode every depth map's proposals are waited for); and speech time. A replay delay is therefore a decision delay in recording time, **not a live end-to-end latency**.

### First warnings: final RC vs earlier versions (deterministic `--sync` unless marked)
Version key:
- **Final RC**: `rc_v90` code as packaged (hazard_layer.py 0818e5fd, detect_demo.py b65c2103). Runs 03:40-04:23 from a copy whose code files are byte-identical to `rc_v90` (verified 09:10).
- **v8.0 det.**: `dev_v80` hazard_layer.py 5ae0d5d9, deterministic runs 04:26-04:37.
- **v8.0 paced**: an earlier version in non-repeatable real-time replays (00:56-00:58). Shown only because those were the failures that motivated the work.

| Segment / object | v8.0 paced (not repeatable) | v8.0 det. | **Final RC det.** |
|---|---|---|---|
| S1 stool (window from 22:02:40) | 5.2 s | 4.3 s | **4.6 s** (URGENT) |
| S1 bag (window from 22:03:37; the "56 s" case) | 68.1 s | **0.7 s** | **5.5 s** (URGENT) |
| S3 stool (window from 22:05:22) | none | **0.6 s** | **6.2 s** |
| S3 bag, final scene (window from 22:05:45) | none | none | scorer: **NONE**. A matching RC decision exists at 22:05:44.0, 1.0 s before the labelled start and outside the -0.5 s tolerance. Read it as "warned at about visibility; window labelled late". |
| S3 bag, pre-re-aim, mostly below the bottom edge of the image | none | none | **none** (also not warned by the baseline) |
| S4 clear floor: dressing table at the end of the walkway | 0.0 s | (not run) | 0.6 s |

**What this supports, and what it does not:**
- In the deterministic replays, the final RC was **slower than v8.0 on all three objects both warned**: +0.3 s, +4.8 s and +5.6 s.
- It decided on one object v8.0 never warned: the S3 final-scene bag, at about the time it became visible.
- v8.0's long silencing (68 s, and the 56 s seen live on 2026-11-14) and its S3 stool miss appeared **only in paced runs**, so they are timing-dependent.
- Across 6 paced runs plus the deterministic run, the RC never missed the S1 bag: 1.7-6.4 s paced, 5.5 s deterministic. Those paced RC runs were of **earlier RC builds**, not the final code.
- Correct claim: **the RC removes a timing-fragile silencing failure, at the cost of several seconds on the warned objects.** It is not faster.
- One objective miss remains: an object cut off by the bottom edge of the image (closer than the camera's floor view, about 1.5 m) is not proposed.

### False / questionable alerts and repeats (shadow decisions, never spoken)
The **RC column is the final RC**, deterministic (`--sync`), runs 03:40-04:23. The v8.0 column is deterministic only where it is not marked "paced". "Repeats" = a decision at the same image place within 60 s (coarse: after a camera move a different object in the same image spot also counts).
| Clip | v8.0 NEW / URGENT, repeats, dup. | **RC** NEW / URGENT, repeats, dup. | RC questionable decisions (snapshot review) |
|---|---|---|---|
| Bag / stool window 22:02:30-22:06:55 (handled camera, a person moving) | paced: 9 / 4, 2, 3 | 20 / 9, 16, 2 | about 12 of 29: door / frame edges at the walkway end (incl. 2 thin door-frame slivers, central-zone rule), drawer / bed corners; about 7 more are a person's body parts not recognised as a person |
| Walk 11:27-11:34 | 13 / 1, 7, 2 | 21 / **3**, **13**, 3 | the repeats are mostly the dressing table / wardrobe re-proposed while walking and turning; the 3 URGENT are real approaches (incl. the pillow) |
| Pillow 20261113-164547 (10 min) | paced: 1 / 0, 0, 0 | 4 / 1, 0, 0 | 1 narrow piece of the dressing table's edge; URGENT = camera moved closer to the dressing table (genuine) |
| 163931 / 163119 / 153906 (ceiling) | paced: 3/0 , 3/0 , 0/0 | 1 / 1 / 0, 6 / 0 / 3 rep., 0 | 163119: wardrobe / door re-proposed while panning; 153906: layer unavailable (no floor) = correct |
| Clear-floor stretches (C1-C3, S4) | dressing table only | dressing table only | nothing on open floor or flat litter |

**Assessment:** the RC trades more decisions (structures at the walkway end, re-announced large structures while walking, people's body parts) and slower first warnings than deterministic v8.0 for removing a timing-dependent silencing failure and catching more approaches as URGENT. Under the strict scorer it has one NONE (the window labelled late), plus the objective bottom-edge miss. With speech on, that rate would be noticeably chattier than the existing warnings while walking. That is the main reason the new layer stays silent.

### Warning delay
- First warning of the known objects, **final RC**, deterministic, definition above: 4.6 / 5.5 / 6.2 s; dressing table 0.6 s; plus one strict-scorer NONE (decided 1.0 s before the labelled window). The baseline's own first warnings are unchanged.
- First sighting of a proposal -> NEW: median 0.4-0.9 s, max about 3 s. **Earlier RC builds**, paced replays; not re-derived on the final RC.
- Depth age at decisions: median 0.26-0.49 s, max 0.54 s. **Earlier RC builds**, paced replays. By construction (unchanged in the final RC) no decision is taken on depth older than 0.6 s.

### Combined runtime and resources
**Final RC live, muted (2026-11-15 09:27-09:36, `checks/rc90_live_check.sh`; seated, bag and stool in view, no `--hazard-speak`, no images saved):**
| Measure | Result |
|---|---|
| Startup to first frames | 6.8 s (7.3 s in an aborted earlier run at 09:17) |
| Frame rate, two 3-min blocks | mean 14.5 / 14.2 fps, min 13.9 / 13.1 |
| Read-to-decision latency, whole run | median 47.6 ms, p95 56.6 ms, max 58.1 ms (n=265) |
| GPU / power (tegrastats) | GPU median 37 %, peak 99 %; power median 6.3 W, peak 6.8 W; over-current events 0 before and after |
| Crash (kill -9 of the demo) | supervisor restart; frames again 6.3 s after the kill |
| Frozen-process proxy (kill -STOP) | detected at 8 s, killed, restarted; frames again 14.5 s after the freeze; frozen pid gone. **Proxy only: not a GPU fence stall.** |
| Camera unplug / replug | demo log: frames normal until 09:32:32.1, "Camera disconnected" 09:32:35.5, "Camera working again" 09:32:39.1, **no restart**. The exact unplug moment is not recorded, so detection took at most about 3.4 s. (The script's own 6 s reading was taken before the cable was actually out; it is invalid.) |
| Speech | muted throughout; `--hazard-speak` absent on every demo process (6 checks); 0 tracebacks |
| Shadow decisions (not spoken) | 11 in 9.6 min. **After each restart the layer re-decided the same two objects** (bag / stool boxes) as NEW, because warning memory does not survive a restart: with speech on, every restart would repeat those warnings. After the camera reconnect: 2 shadow decisions and 1 baseline alert (floor region, 99 % of corridor width) within 3 s; not reviewed (no images by design). |

The table below holds the **earlier** figures, kept for comparison.
| Measure | Value | Version and source |
|---|---|---|
| Live fps, layer + proposals in a 1-thread child process, vs v7.8 | 14.4 vs 15.05 (min 13.8) | **v8.0**, live, 2026-11-14 23:03 |
| Read-to-decision latency (filter, unchanged path) | live 46.5 ms median; paced replays 47-51 ms median, p95 about 80-105 ms | live: **v8.0 / v7.8**; paced: **earlier RC builds** |
| Proposal computation (child process; obstacle_proposals.py unchanged since 2026-11-14 23:02) | median 44-62 ms per depth map, about 4 maps/s | paced replays (**earlier RC builds**) and the main-loop harness (**final RC**, 04:38) |
| Hazard layer per frame | about 1-2 ms | **v8.0**, live stage timings |
| Resources during a paced replay | RAM 2.7 / 7.6 GB, GPU 27 % median (99 % peak), CPU about 19 % per core, 5.7 W median (6.2 W peak), Tj max 47 C, over-current events 0 | **earlier RC build** (before the final hazard_layer / detect_demo), tegrastats 02:00 |
| Main loop on saved frames (harness: real `main()`, saved frames instead of the camera) | runs, decides bag / stool in about 1-3 s, publishes hazard objects to Buddy's state, clean shutdown with summaries, no leftover process | **final RC**, 04:38 |

### Recovery and robustness
- Re-verified tonight: depth stalled / failed or no floor -> layer "unavailable", no decision, baseline unchanged (tests); hazard-layer exceptions caught and counted (0 in every run); proposals child process exits with the demo (no leftovers).
- **Unexplained GPU stall: recovery NOT demonstrated.** One replay (an earlier RC build, 01:30, not under the supervisor) left its main thread waiting on a GPU fence (`dma_fence_default_wait`) for about 10 min, with GPU at 99 % and no over-current events. Cause **unknown** (the kernel log needs root). It was the first such stall in about 30 replays that night, and it has not happened live.
  - **Observed:** the stalled process was in interruptible sleep (state S, not D). A manual TERM/KILL ended it, the GPU went idle, and later replays ran normally. That was one manual kill, not the watchdog.
  - **What the watchdog does:** the demo writes its heartbeat from its main loop, so a main-loop stall stops the heartbeat. After 8 s the supervisor sends TERM, then KILL after 1 s, and restarts the demo. Hang detection plus restart was verified on 2026-11-13 with a **frozen-process proxy** (`kill -STOP`) under v7.5's supervisor, which is the same code.
  - **Not shown:** that the watchdog's kill and restart recover from a real GPU fence stall. Open questions: whether a process stuck in that wait always dies on KILL, and whether a restarted demo gets a working GPU if the stall is GPU-wide. A stall in the depth thread alone would not stop the heartbeat; the layer would just go "unavailable", which is tested.
  - Until a stall of that type is seen and recovered under the supervisor, **do not describe the watchdog as covering it.**
- Not re-run tonight (live capture off): crash restart, hang proxy, camera unplug and WILLEN reconnect under the RC supervisor. It is the same code as v7.5's supervisor (passed 2026-11-13). The muted check script `~/safestep/checks/rc90_live_check.sh` (below) covers crash, hang proxy and camera unplug.

### Test suites on the RC (all passed)
hazard layer unit 16, identity I1-I14 (incl. appearance I14a-c), RC integration (scene answer, stale data, queued-phrase drop, shared speech gap, speech opt-in), proposals 11, prio, depth, end-to-end regression (13 pass, 2 known gaps: P2b growth disabled, N2 a flickering narrow fragment is warned once), Buddy suite (simulated: urgent interrupts chat in 57 ms; no distances; never "clear"), and the existing v7.5 / v7.6 / filter / floor / health / naming / ports / repeats / sensors / speaker / degraded / ToF suites.

## Reproducibility, backup and state at delivery (04:42)
- **RC code:** `~/safestep/rc_v90` (hazard_layer 0818e5fd = the exact file evaluated), `SHA256SUMS_rc90.txt`, `DEPENDENCIES_RC90.txt`. Software: L4T R36.4.4, kernel 5.15.148-tegra, Python 3.10.12, numpy 1.21.5 (never upgrade), OpenCV 4.8.0, TensorRT 10.3.0, plus engine sha256s.
- `tests/make_v82.py` rebuilds hazard_layer.py from v8.0's (every change and its confirmed cause is annotated there). `tests/depth_replay.py --hazard --sync` gives deterministic replays; `tests/seg_score.py`, `ab_score.py` and `hazard_score.py` score them. `tests/main_harness.py` runs the real main loop on saved frames.
- **Backup:** `~/safestep-backups/safestep-rc_v90-20261115-0442.tgz` (copy in the laptop's `safestep-backups/`), sha256 e3cf9903db603064720da4881fad1dcb17fce2c683c263ef5456678979142289, verified identical on both. Contains 0 images. Sources also in `safestep-handover/pending_rc90/`.
- **v7.5:** detect_demo 4cab181a, unchanged.
- **Nothing is running** (no demo, no supervisor, nothing on the camera). Live capture stays off as requested at about 01:10, so v7.5 was deliberately NOT restarted (restarting it opens the camera). Start it with `~/safestep/proto_v75/start.sh --start-muted` when wanted.
- **ESP32:** not on USB (it does not enumerate). Nothing invented or reset.
- **WILLEN:** connected A2DP at 80 % (fixed 2026-11-14 22:43). No sound was played overnight.

## Honest bottom line
- **Working and verified on saved footage:** the existing warnings (unchanged); a class-independent depth-geometry hazard layer that keeps one record with the filter tracks, decides on every bag / stool appearance in the failure segments except the object cut off by the bottom edge (final RC, deterministic: 4.6-6.2 s, slower than deterministic v8.0; the S3 final-scene bag 1 s before its labelled window), catches approaches as URGENT, stays silent on clear floors, never says "path clear", and steps aside when depth is stale; Buddy grounded in that record; supervision and recovery code as in v7.5.
- **Not good enough to speak yet:** with speech on it would be noticeably chattier than the existing warnings while walking (re-announced large structures, door-frame edges, people's body parts not recognised as a person). Narrow hazards are handled only by a central-zone rule (far pole vs door-frame edge indistinguishable; never filmed for real). Objects cut off by the bottom of the image are missed. All thresholds were set on development footage, and paced replays are not repeatable (deterministic mode added).
- **SafeStep is NOT dependable for independent walking.** No independent evaluation, no live run of the RC (capture off), metric depth unverified.

