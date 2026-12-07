# SafeStep v7.5 PROTOTYPE (2026-11-13)

**Status: NOT VALIDATED. Not dependable. Do not rely on it for walking.**
This is the most stable software build available on the current hardware. "Stable" means: tested
recovery from crashes, hangs, audio and sensor failures in software. It does NOT mean safe for
independent walking; see "What still prevents independent walking use" at the end.

Folder: `~/safestep/proto_v75` on the Jetson (copy in the laptop backups). Nothing outside this folder
was changed (the live v7.2 and dev v7.4 are untouched).

## What it is
- Obstacle logic: identical to the live v7.2 (+ urgent lead-in "Warning,"). Checked by replaying recorded
  development footage through both versions (results below).
- Buddy: features FROZEN at v7.4c. Runs by default with the fixed commands only (status, repeat warning,
  describe, stop). The conversation model is off unless `--chat` (it cost about 0.7 fps and up to 4 fps dips).

## Changes in v7.5 (dependability only)
| Area | Change | Why |
|---|---|---|
| Audio | Keep-alive: a -66 dBFS noise floor keeps the Bluetooth stream open between phrases, only while the voice is ON | PulseAudio suspends the WILLEN stream after 5 s idle; WILLEN then loses the start of the next phrase |
| Audio | Speaker reconnect: if WILLEN drops, ask BlueZ to reconnect the paired device every 15 s; when it is back, make it the default output | before: speech silently went to another output |
| Audio | On unmute: "Voice on." (+ what is not working) | starting muted hid the startup problems |
| Microphone | Buddy ignores mic audio while SafeStep speaks (+0.6 s tail for speech that plays after the mic opened) | the mic transcribed Buddy's own reply and a warning as the user's words |
| Processes | Supervisor: one instance; starts feed, buddy, demo; restarts on crash (back-off 1-30 s) and on hang (heartbeat > 10 s old); keeps voice state; says "SafeStep restarting"; after 6 failures in 5 min says "SafeStep has stopped working. Do not rely on it." every 30 s | before: started by hand, no watchdog; a crash meant silence |
| ESP32 feed | Reset back-off 6-12-24-48-96-120 s, stops after 6 resets, then only listens; reset pulse errors no longer drop the link | after today's power-on it reset the ESP32 every 6 s forever (15 times in 90 s) |
| Voice | All 159 SafeStep phrases (warnings, urgent, status, assembled problem lists, supervisor) in Buddy's Piper voice, pre-rendered by a separate process and kept in voice_cache/; a missing phrase falls back to espeak at once; status messages may wait up to 1.5 s for the new voice, never while a more important message waits | owner: "Buddy's voice is more clear" |
| Voice | SafeStep's own status message cut by a warning ("SafeStep ready.") is said again after it; Buddy chat never resumes | owner heard only "Obstacle ahead" after a restart |
| Supervisor | Restart message shortened to "SafeStep restarting." (Piper) | the 5 s version collided with "SafeStep ready" |
| Tests | 2 existing tests fixed (test data drift / changed queue rule); all suites pass | |

## Start / stop  (exact commands, options and rollback: COMMANDS.md)
```
~/safestep/proto_v75/start.sh                 # voice ON, buddy commands, sensors
~/safestep/proto_v75/start.sh --start-muted   # voice muted (unmute: kill -USR1 $(pgrep -f proto_v75/detect_demo.py))
~/safestep/proto_v75/stop.sh
```
Logs: `~/safestep/logs/v75_latest/` (supervisor.log, demo.log, buddy.log, sensor_feed.log).

## Rollback
1. `~/safestep/proto_v75/stop.sh`
2. Live v7.2 (unchanged): `~/safestep/run_demo.sh --floor --sensors --audio-prefer bluez --start-muted`
   or dev v7.4: `~/safestep/dev_v74/safestep_start.sh`
3. Nothing else to undo: no system settings, firmware, packages or autostart were changed. The only runtime
   actions v7.5 takes outside its folder: `bluetoothctl connect <WILLEN>` and `pactl set-default-sink` when
   WILLEN drops and returns, and RTS resets of the ESP32 (normal reset, never the bootloader, never writes).

## Measured results (2026-11-13; S = software/simulated, H = real Jetson hardware, voice muted)
| What | Result | Kind |
|---|---|---|
| Obstacle warnings vs live v7.2, 2 DEVELOPMENT recordings (18.3 min, 15,509 frames) | 20 / 20 warnings byte-identical (same frames, words, order) | replay |
| Existing test suites on v7.5 | speaker 8, degraded 5, health 10, sensors 13, filter 17, naming 17, repeats 17, floor 26: all pass | S |
| New v7.5 checks (tests/test_v75.py) | 24 / 24 pass | S |
| Startup to first frames (start.sh) | 4.6 s | H |
| Frame rate, buddy without model, 60 s | 16.0 fps mean (min 15.5), loop 47 ms (max 49) | H |
| Demo hard crash (kill -9) -> frames again | 3.2 s | H |
| Demo frozen (SIGSTOP) -> frames again | 10.2 s, 11.5 s (8 s detection + 1 s kill + restart) | H |
| Buddy crash -> restarted; demo kept running | 1 s; demo frames continued (143 -> 271) | H |
| Keep-alive while muted | nothing plays (0 processes; test: 0 bytes) | H + S |
| Urgent message interrupts with keep-alive running | yes, < 300 ms (simulated speech) | S |
| Mic feedback, owner's 19 saved questions replayed with real log timings | 3/3 real feedback cases removed (Buddy's own reply x2, "Obstacle ahead" x1); 15/15 clean questions unchanged | replay |
| ESP32 feed on garbled data | 3 resets with growing waits, then listening only; valid data accepted again (virtual port) | S |
| Jetson over-current events during all of the above | 0 (hwmon3 oc3) | H |
| Bluetooth sink idle state | RUNNING all the time: speech-dispatcher's dummy module holds a stream open, so the clipped starts are NOT PulseAudio suspending; the likely cause is WILLEN itself gating digital silence (keep-alive targets this; unproven) | H |

| New v7.5 checks after the batched-check fixes | 31 / 31 pass; speaker, degraded, health, sensors suites pass | S |

## Batched check with the owner (2026-11-13 12:37-13:31, seated, WILLEN 80 %)
| Step | Result | Evidence |
|---|---|---|
| A. ESP32 buzzer (hand 5 cm from the front sensor) | **PASS**: beeped, stopped when the hand moved away | owner |
| A. ESP32 USB link | **FAIL (hardware, intermittent)**: garbled after power-on; dropped 12:25:13; not seen after a firm re-seat; came back by itself 12:40:43 with clean data; dropped again 13:04:22 while only listening (bulk transfer stall, then disconnect). Power LED stays on: data path (cable or micro-USB socket) suspected | kernel log, passive reads |
| B. Clipped start, keep-alive off / on | Complete both times ("Obstacle ahead" heard in full); keep-alive inaudible (no hiss). Clipping did not occur, so the keep-alive benefit is **UNVERIFIED**. Keep-alive setting stays ENABLED (no audible cost); it runs only while the voice is ON, so it is not running while SafeStep is muted | owner + monitor (both sent complete) |
| B+. Warnings in Buddy's Piper voice | **PASS**: "clear", complete; sent 0.07 s after the call (espeak 0.02-0.05 s) | owner + monitor |
| C. Crash with voice on | 1st: unclear/cut (5 s restart message collided); 2nd: only "Obstacle ahead" heard (restart message lost, "ready" cut by a warning). Fixed (short Piper message, status repeated after warnings). 3rd: **PASS**: all three phrases heard; recovery 6.5 s (3.2-3.5 s when the ESP32 is connected) | owner + monitor recording |
| D. WILLEN off / on | **PASS**: loss detected within ~5 s, reconnect requested every ~15 s, back at 13:25:40 and "Audio output working again." heard | log + owner |
| E. Mic feedback, harmless test phrase played while the mic was open | **PASS** (twice): 5.3 s / 3.7 s ignored by the SOFTWARE mask, 0 words heard, "I didn't hear anything." The mic was live: webcam source not muted (50 %), ALSA capture on (207/256), room sound captured afterwards (rms 156-22107, never 0). Not recorded: the test phrase's level at the mic during E (no audio was saved); the same mic picked up WILLEN speech in 3 of the owner's saved recordings | buddy + demo logs, mic check 13:35 |
| Finish | muted (so the keep-alive is not running), WILLEN 80 %, over-current 0 | |
| Real warning delay through WILLEN (tests/bt_latency.py, 2 announced phrases, 15:33 and 15:35) | Jetson command -> sent 40-45 ms; sent -> heard in the room 290-327 ms (two methods); **total about 0.33-0.37 s** before "Obstacle ahead" starts sounding (the phrase itself lasts about 1 s). Mic heard WILLEN weakly (about 2-3x room level): +-50 ms | monitor + mic recordings |
| Detection time, seated, muted (15:39-15:42, object held 1 m in front 3 times; camera aimed at the ceiling) | Detected -> warning decided 0.32 s and 0.41 s (as designed, 6/8 frames). Appear -> detected: arm/person about 0.3 s (total appear -> decided about 0.7 s, + 0.35 s output = about 1.05 s to sound); a plain black box: about 11 s late (as "cell phone") once, MISSED once. Unrecognised objects not standing on visible floor can be missed entirely | frames + detector log (recordings/20261113-153906, development data) |
| Floor-object test after re-aiming (16:31-16:33, pillow on the floor about 1 m ahead; camera level, floor in view, but resting on the bed and MOVING throughout) | Pillow visible from at least 16:32:24, warned by the floor model ("obstacle (no label)") at 16:32:28.65: >= 4 s. The moving camera repeatedly restarted tracking ("seen again after camera motion"). The 3 rounds could not be separated. INCONCLUSIVE for detection time; shows that camera motion can delay floor-model warnings by seconds (relevant for a worn camera) | frames + detector log (recordings/20261113-163119, development data) |
| Floor-object repeat, camera FIXED on a table (16:39-16:42) | Pillow present at start: warned. Removed about 16:41:04, put back about 16:41:47 (44 s later, same place): NOT announced; it was matched to the already-warned obstacle (60 s repeat memory). Only one re-placement in the recording, so detection time is still unmeasured. While the camera was still, the pillow was tracked continuously (no motion restarts) | frames + detector log (recordings/20261113-163931, development data) |
| **Detection time, camera fixed, spoken cues, 3 placements >= 70 s apart (16:47-16:53)** | Round 1 (middle): landed -> warning decided **0.3 s**; appeared -> heard about **1.2 s**. Round 3 (middle): **2.9 s**; about **3.8 s** (cause not identified). Round 2 (landed at the right, partly in the corridor; camera had been nudged): **not warned** while lying there (about 20 s). Stationary camera, one room, one object: a lower bound for walking, not a validation | cue log + frames + detector log (recordings/20261113-164547, development data) |
| **Why rounds 2/3 were slow** (offline replay of the same frames, per-frame trace, 17:03-17:10) | Replay from the recording start reproduced the first 4 warnings exactly but warned round 2 at 16:50:27.7 (live 16:50:48.1) and round 3 at 16:52:03.1 (live 16:52:05.4). Not the repeat memory. Cause: the pillow's label flickers (bed / umbrella / bed / floor "obstacle (no label)"); every label change starts a NEW track, and its 6-of-8-frame confirmation restarts from zero. For borderline objects, tiny pixel differences (live camera vs saved JPEG) decide whether 6 frames are reached: the delay is effectively random (0.3 s, 3 s, 20 s). Possible fix (NOT applied, needs owner decision + held-out validation): confirm per physical object/place, independent of label | tests/replay_clip.py --trace |
| After the check | WILLEN volume is now set to 80 % at start-up and after every reconnection (it came back at 82 %); verified at start-up 13:37:46, not yet on a real reconnection | log |

## What still prevents independent walking use (exact list)
1. **No distance or time-to-contact.** The camera gives "something in the image corridor", not how far.
   The ESP32 ToF sensors reach about 20-30 cm only. The forward VL53L5CX/Pico link is not built (hardware
   not bought).
2. **Warning timing never measured while walking.** Measured stationary: output about 0.35 s; obstacle appeared
   -> heard 1.2 s and 3.8 s for a pillow in the path, and one off-centre placement was not warned. With a moving
   camera, warnings were delayed by seconds. Detection while approaching an obstacle on foot is unmeasured.
3. **No validation.** v7.2 obstacle logic (= v7.5) has only development replays; the one scored walk
   (v7.1) became development data. False warnings during normal walking and missed obstacles are unmeasured
   on held-out footage.
4. **Hazards not covered or never tested:** stairs down, kerbs, drop-offs, holes (must not be tested by
   approaching them), head-height and overhanging obstacles, glass, thin poles, moving people and vehicles,
   outdoors, low light; all data comes from one bedroom.
5. **ESP32 USB link intermittent:** garbled at power-on and dropped twice today while untouched by software
   (cable or micro-USB socket suspected; try a known-good data cable and strain relief). While it is down,
   SafeStep has no close-range data (it says so). The ESP32's own buzzer was verified working
   independently. The front sensor connection was already intermittent; left/right labels are provisional.
6. **No independent audio-failure signal.** If WILLEN is off, flat or garbled, the Jetson cannot alert by
   another channel (no Jetson -> ESP32 buzzer link). v7.5 detects a disconnected speaker and reconnects it,
   but cannot detect garbled or inaudible sound, and while WILLEN is off warnings go to an output with no
   speaker. The clipped phrase start did not occur in today's checks; the keep-alive's benefit is unverified.
   A status phrase can still be lost if a warning interrupts it repeatedly for more than 10 s.
7. **Not wearable:** camera and ESP32 on cables to a Jetson on a table, no battery, mount or enclosure;
   camera height and tilt unmeasured (the corridor assumes them). On 2026-11-13 the camera was aimed at the
   CEILING and rolled about 30 degrees: no floor in view, so the floor model cannot work and floor obstacles cannot
   be seen. It must be re-aimed (level, slightly down) before any further obstacle test.
14. **Label flicker restarts confirmation:** an object the detector is unsure about changes label from frame to
    frame; each change starts a new track and restarts the 6-of-8 confirmation, so its warning can be delayed by
    seconds or tens of seconds (2026-11-13: 0.3 s / 2.9 s / about 20 s for the same pillow). The likely main cause
    of slow or missing warnings for everyday objects (bags, boxes, clothes).
13. **Repeat memory hides a new obstacle at an old spot:** a warned obstacle is remembered for 60 s (so camera
    turns do not repeat warnings). An obstacle that appears where a warned one was, within 60 s, is not announced
    (seen 2026-11-13 16:41:47 with a pillow put back after 44 s).
12. **Detection coverage:** objects the detector does not recognise (e.g. a plain box) are found only by the floor
    model, and only when they stand on visible floor; held or overhanging ones can be missed (seen 2026-11-13).
8. **No automatic start at power-on and no power-on self-test** beyond the startup checks. The supervisor
   is ready; installing it as an autostart is a system change that needs the owner's approval.
9. **A frozen demo is blind for about 10 s** before the restart (8 s detection), and a restart takes
   3-4 s; "SafeStep restarting" is spoken only while the voice is on.
10. **Controls:** mute, push-to-talk and commands need the Jetson keyboard/window or SSH; no wearable control.
11. **Object names are unreliable** (one-room thresholds); the walking corridor is fixed in the image.

## Batched check (one session with the owner)
Announce every sound first; one sound at a time; read the volume right before playing.
A. ESP32: re-seat its USB cable once (no repeated resets); passive read; hand near the front sensor -> buzzer?
B. Clipped start: "Obstacle ahead" once without, once with the keep-alive (tests/audio_ab.py). Which start
   was complete? Any hiss between phrases?
C. Crash recovery with voice on: kill the demo -> "SafeStep restarting..." then "SafeStep ready."
D. Speaker drop: WILLEN off 10 s, on again -> automatic reconnect, "audio output working again".
E. Mic feedback: press t, start speaking; a phrase is played 1 s in -> the log shows it was ignored.
