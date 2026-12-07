# SafeStep AI: report details (collected 27 November 2026)

**How to read this file**

- Everything here comes from the code, configs, notes and logs in `Desktop\csa0312 lazy\` (mainly
  `safestep-handover\v917\src`, the current build v9.17) or from command output seen while working on the Jetson on
  25 and 26 November 2026.
- **The Jetson could not be reached when this file was written** (not on the same network). So no benchmark, test
  or `pip freeze` was run today. Numbers marked *(session, 25/26 Nov)* were printed by the Jetson during those
  sessions; their files are on the Jetson, not on the laptop.
- "NOT FOUND" means the fact is not in any file I could read. Nothing is estimated.
- Source short names: **HANDOVER** = `safestep-handover\SAFESTEP_FULL_HANDOVER_20261125.md` (describes v9.16.1, one
  day older than the current build), **INSTALL** = `safestep-handover\INSTALL_AND_CONFIG.md` (13 Nov),
  **LINKED** = `safestep-handover\LINKED_DOWNLOADS.md`, **src** = `safestep-handover\v917\src`.
- Careful with three things that differ from the template questions in your brief:
  1. Distance is **not** computed from focal length or known object heights. It is the output of a depth neural
     network (section 3.3). There are no focal-length or object-height constants in the code.
  2. "Move left / move right" has **never been heard on the real device** (section 6.4).
  3. The detector's on-screen version label still reads "SafeStep v9.15 DEV" in normal mode (`src\detect_demo.py`
     line 1561); the build is v9.17.

---

## 1. PROJECT OVERVIEW

### 1.1 What the system does, end to end

1. A USB webcam gives 1280x720 pictures to a Jetson Orin Nano.
2. Three neural networks run on the Jetson's GPU (TensorRT, FP16): YOLO11n finds named objects, SegFormer-B0 marks
   the floor (and steps/stairs), Depth Anything V2 estimates how far each surface is.
3. A tracker follows each object. A filter decides whether it stands in the "walking corridor" (a fixed region of
   the picture) long enough to matter. A second layer ("hazard layer") finds upright things on the floor from the
   depth map even when YOLO has no name for them.
4. When an obstacle is confirmed, one short sentence is spoken through a Bluetooth speaker, for example
   "Possible chair on your left. Please pause." With `--guide` the ending can become "Move left." / "Move right."
   when the floor on that side looks open.
5. An ESP32 board with four short-range distance sensors and a water probe sends readings over USB. The Jetson
   speaks "Very close, left sensor." or "Water detected. Please pause."
6. "Buddy" is a voice assistant on the same Jetson: it listens (Vosk), answers general questions with a small local
   language model (Qwen2.5 1.5B), speaks with Piper, and answers "what is in front of me", "do you see a chair",
   "can you guide me" from the camera's current state, and weather questions from an online service.
7. All speech goes through one queue with priorities, so a warning interrupts Buddy.

Status as written in the project's own notes: a prototype, **not validated for walking**.

### 1.2 Folder structure

```
Desktop\csa0312 lazy\
├─ safestep-handover\                  all notes, one subfolder per version (v92 ... v917)
│  ├─ SAFESTEP_FULL_HANDOVER_20261125.md   full description of v9.16.1 (hardware, history, measured results)
│  ├─ INSTALL_AND_CONFIG.md                platform and library versions, model build commands
│  ├─ LINKED_DOWNLOADS.md                  model download sources and checksums
│  ├─ TAPE_CHECK_20261114.md, DEPTH_V77.md distance check against a tape measure
│  ├─ HAZARD_V80_V81.md, PROPOSALS_V79.md, PRIO_V78.md, RC_V90_HANDOVER.md, V91_BUDDY_BUILD.md   design notes
│  ├─ SERIAL_PORTS_ESP32_PICO.md, TOF_V76_DEV.md, COMMANDS.md, PROTOTYPE_V75.md, DEV_V76B.md, OPS_AUDIT_V76.md
│  ├─ v916\                             reports and evidence for v9.16 / v9.16.1
│  │  ├─ report_v916_section.md, OVERNIGHT_REPORT.md, OVERNIGHT_LOG.md, DEMO_SCRIPT.md, SAFESTEP_PROJECT_ANSWERS.md
│  │  ├─ ppt_frames_20261124\           3 PNG frames for slides (detection, floor segmentation)
│  │  ├─ live_v916a_20261124\, stationary_v916_20261123\, stationary_v916a_20261124\, water_v9161_20261124\
│  │  └─ audit_v916\                    test-suite logs before/after
│  └─ v917\                             CURRENT BUILD
│     ├─ DEMO_CARD_v917.md              commands and what to show
│     ├─ src\                           the code (see below)
│     ├─ src_before_run5\, _run9\, _run16\, _run17\, _run18\   snapshots before each change
│     ├─ tools\                         demo.sh launcher, patch_run1..18.py, latency_bench.py, eos_probe.py ...
│     ├─ run_20261125\                  room_once.jpg, view_2104.jpg (two saved camera pictures)
│     └─ safestep_v917_20261125.tgz, v917_bundle.tgz   code archives (made 25 Nov, before the 26 Nov changes)
├─ safestep-backups\                    backup archives 8-15 Nov, 5 recordings (.tar), early docs and scripts
└─ (DBMS_Completed\, *.png: other coursework, not SafeStep)

Desktop\safestep jetson\                copy of the Jetson tree up to dev_v91 and review packages v92..v915
```

Code in `safestep-handover\v917\src` (line counts from `wc -l`):

| File | Lines | What it does |
|---|---|---|
| `start.sh` | 83 | Connects the speaker, stops other builds, opens a display if there is none, starts the supervisor |
| `stop.sh` | 24 | Stops this build's processes |
| `supervisor.py` | 313 | Starts and watches the processes; restarts a crashed or frozen one |
| `detect_demo.py` | 3238 | Main program: camera, YOLO, tracker, obstacle filter, naming, guidance wording, health checks, the speech queue, the window |
| `hazard_layer.py` | 1142 | Follows depth-geometry obstacles over time and decides NEW / URGENT warnings |
| `obstacle_proposals.py` | 418 | Fits a floor plane to the depth map and proposes upright regions |
| `depth_est.py` | 230 | Depth model wrapper and per-object distance estimate |
| `route_guidance.py` | 91 | "Move left / right" rule (floor lanes) |
| `prio_shadow.py` | 143 | Logs a nearest-first order (log only) |
| `voice_cache.py` | 195 | Pre-renders every fixed phrase with Piper |
| `buddy_link.py` | 157 | State file and socket between the detector and Buddy |
| `buddy\buddy.py` | 1423 | Buddy: microphone, speech recognition, routing, language model, speech |
| `buddy\responders.py` | 490 | Intent rules and the scene / find / guide answers |
| `buddy\safety.py` | 186 | System prompts and the walking-safety guard |
| `buddy\session.py` | 72 | Conversation memory (RAM only) |
| `buddy\weather.py` | 145 | Weather answers from Open-Meteo |
| `buddy\buddy_ctl.py`, `say_ctl.py` | 24, 15 | Send commands to Buddy from a shell |
| `esp32\sensor_feed.py` | 351 | Reads the ESP32 over USB serial (read-only) |
| `tof\` | - | Code for a forward sensor that was never bought (simulated only) |
| `tests\` | - | Test files, run by `tests\run_tests.sh` |

The floor model code (`floor_obstacles.py`, imported at `detect_demo.py` line 2572) is **not** in `v917\src`; on the
Jetson it lives in `~/safestep/floor/` (HANDOVER section 3). An older copy is in `safestep-backups\floor_obstacles.py`.

On the Jetson (from HANDOVER and the 25/26 Nov sessions): `~/safestep/dev_v917/` (build), `~/safestep/demo.sh`
(launcher), `~/safestep/models/` (engines), `~/safestep/config/` (`label_naming.json`, `buddy_weather.json`,
`demo_mode`), `~/safestep/logs/v917_<date-time>/` (`demo.log`, `buddy.log`, `supervisor.log`, `sensor_feed.log`),
`~/safestep/dev_v917/logs/*.jsonl`, `~/safestep/checks/audit_v917/`.

---

## 2. HARDWARE

| Device | Detail | How it is connected / configured | Source |
|---|---|---|---|
| Computer | Jetson Orin Nano dev kit, power mode 25 W. Your brief says "Orin Nano **Super**"; the notes only say "Jetson Orin Nano dev kit" | - | HANDOVER s.2, INSTALL s.1 |
| Camera | Lenovo FHD USB webcam | `/dev/video0`, MJPEG 1280x720 at 30 fps, GStreamer: `v4l2src ! image/jpeg,width=1280,height=720,framerate=30/1 ! nvv4l2decoder mjpeg=1 ! nvvidconv ! ... ! videoconvert` | `detect_demo.py` lines 2325, 2498-2499 |
| Microphone (default) | The webcam's own microphone | PulseAudio source `alsa_input.usb-Sonix_Technology_Co.__Ltd._Lenovo_FHD_Webcam_Audio_SN0001-02.analog-stereo`, read with `parec` at 16 kHz mono | `buddy.py` lines 1360, 892 |
| Microphone (headset) | Apple EarPods (USB-C), chosen automatically when plugged in | Needs the Jetson USB-C port in host mode: `echo host \| sudo tee /sys/class/usb_role/usb2-0-role-switch/role` (after every power-on) and the card profile `input:mono-fallback` | `DEMO_CARD_v917.md`; session 26 Nov |
| Speaker | WILLEN Bluetooth speaker, MAC `50:5E:5C:19:C3:E1` | PulseAudio sink `bluez_sink.50_5E_5C_19_C3_E1.a2dp_sink`; `start.sh` runs `bluetoothctl connect` and sets the `a2dp_sink` profile; volume set by `--sink-volume` (100 in the demo launcher, default 80) | `start.sh`, `supervisor.py` lines 124-126 |
| Sensor board | ESP-WROOM-32 dev board, firmware "SafeStep BT" 1.0.0, protocol v1 | micro-USB, CP2102 (USB id 10c4:ea60), `/dev/ttyUSB0`, **115200** baud (8N1 per HANDOVER); the Jetson only reads, never writes | `sensor_feed.py` line 257; HANDOVER s.2 |
| Distance sensors | 4 x VL53L0X time-of-flight behind a TCA9548A I2C multiplexer (address 0x70), I2C 100 kHz | S1 = right (mux 0), S2 = left (mux 1), S3 = front (mux 2), S4 = back (mux 3) | HANDOVER s.2; `sensor_feed.py` lines 27-28 |
| Other parts on the ESP32 | Water probe, buzzer, MPU6050 motion sensor; ultrasonic disabled in firmware | on the ESP32 | HANDOVER s.2 |
| Haptics | None in the code | - | HANDOVER s.2 |
| Wearable arrangement | Per the owner (26 Nov): Jetson in a pocket, chest mount carrying the ESP32 and sensors, water probe in the shoe | - | owner's statement, not in any file |
| Forward long-range sensor | Pico H + VL53L5CX: never bought, software simulated only | - | HANDOVER s.2 |

NOT FOUND: ESP32 GPIO pin numbers and wiring diagram ("No GPIO pin numbers or wiring diagram exist in the notes",
HANDOVER s.2); ESP32 firmware source code; battery / power bank model; camera mounting position and tilt angle;
webcam model number; camera field of view.

---

## 3. SOFTWARE STACK

### 3.1 Platform and libraries

`pip freeze` could not be run (Jetson unreachable). Versions below are from INSTALL and LINKED (recorded 13 Nov).
There is no `requirements.txt` in the project.

| Item | Version | Source |
|---|---|---|
| JetPack / L4T | JetPack 6, L4T R36.4.4 | INSTALL s.1 |
| OS, kernel | Ubuntu 22.04.5, kernel 5.15.148-tegra | INSTALL s.1 |
| Python | 3.10.12 | INSTALL s.1 |
| TensorRT | 10.3.0 | INSTALL s.2 |
| OpenCV | 4.8.0 | INSTALL s.2 |
| numpy | 1.21.5 (must not be upgraded) | INSTALL s.1 |
| vosk | 0.3.45 | INSTALL s.3 |
| piper-tts | 1.8.0 | INSTALL s.3 |
| onnxruntime | 1.23.2 | INSTALL s.3 |
| pyserial | 3.5 (`src\pyserial-3.5-py2.py3-none-any.whl`) | LINKED |
| llama.cpp | tag recorded as v0.9.0, commit `cd959bae99ff4bed22bef2604f45241c09bbb8c8`, CPU-only build of `llama-server` | LINKED |
| System packages | speech-dispatcher, espeak-ng, pulseaudio + bluetooth module, gstreamer1.0-tools, v4l-utils, python3-serial | INSTALL s.2 |
| CUDA runtime | loaded as `libcudart.so.12` through ctypes | `detect_demo.py` line 397 |

Python modules imported by `detect_demo.py`: argparse, collections, ctypes, json, os, queue, shutil, signal,
subprocess, sys, threading, time, wave, cv2, numpy, tensorrt. No PyTorch at run time.

### 3.2 Object detection

| Item | Value | Source |
|---|---|---|
| Model | YOLO11n (Ultralytics), exported from `yolo11n.pt` to ONNX; exact export command "not recorded" | INSTALL s.4 |
| Engine file | `~/safestep/models/yolo11n_fp16.engine`, built with `trtexec --onnx=yolo11n.onnx --saveEngine=yolo11n_fp16.engine --fp16` | `detect_demo.py` line 2324; INSTALL s.4 |
| Runtime | TensorRT, FP16 | same |
| Input size | NOT FOUND as a constant (read from the engine at run time). Output is 8400 x 84, which is YOLO at 640x640 | `detect_demo.py` line 471 comment |
| Pre-processing | letterbox, grey padding 114, BGR to RGB, divide by 255 | `detect_demo.py` lines 459-467 |
| Classes | the 80 COCO classes, plus two internal ones: "obstacle (no label)" (80) and "step or stairs" (81) from the floor model | lines 41-58 |
| Confidence threshold | 0.40 (`--conf`) | line 2326 |
| NMS IoU threshold | 0.45 (`--iou`), `cv2.dnn.NMSBoxesBatched` | lines 2327, 483 |
| Floor model | SegFormer-B0 (nvidia/segformer-b0-finetuned-ade-512-512), engine `segformer_b0_ade_floor_512x288_fp16.engine`, 512x288, run every 2nd frame (`--seg-every 2`) | lines 2365-2367; INSTALL s.4 |
| Depth model | Depth Anything V2 Metric Indoor Small (revision 8078d68a, Apache-2.0), engine `da2_metric_indoor_s_518x294_fp16.engine`, 518x294, at most 5 maps per second (`--depth-hz 5.0`) | `depth_est.py` lines 1-6; `detect_demo.py` lines 2395-2397 |

**Naming rule** (when an object's name is spoken instead of "Obstacle"), `detect_demo.py` `spoken_text` (line 368)
and `borrow_label` (line 328), settings in `~/safestep/config/label_naming.json`:

- the class must be in `name_classes`: person, chair, couch, bed, dining table, bench, backpack, handbag, bottle,
  cup, laptop, tv, potted plant, bicycle, motorcycle, car, bus, truck (`COMMON_CLASSES`, line 324);
- the tracked object's label must agree in at least 70 % (`agreement` 0.7) of its recent frames (`history` 30,
  `min_frames` 10) and its mean confidence must be at least `default_conf` 0.6 (per-class overrides, e.g.
  refrigerator 0.85, cat 0.9, backpack 0.55);
- an obstacle with no label of its own (depth layer, floor region) takes the label of a detection covering at
  least 50 % of the same place in the same frame, under the same threshold and class list.

### 3.3 Distance estimation

There is **no** focal-length formula and no table of known object heights. Two independent sources:

**(a) Camera depth model** (`depth_est.py`):
- The whole frame is resized to 518x294 and fed to Depth Anything V2 Metric Indoor Small. Output: metres along the
  camera's optical axis.
- Per object (`object_depth`, lines 153-183): the box is shrunk (15 % each side, 10 % top, 3 % bottom); floor
  pixels are removed; the nearest cluster is kept (values <= 20th percentile x `near_band` 1.15 + 0.05 m); the
  estimate is its median; at least `min_px` 40 usable pixels are needed.
- Per track over time (`DistanceTracker`, lines 188-220): a value is shown only if the depth map is younger than
  `max_age_s` 0.6 s, the camera moved less than `max_shift_px` 40 px, and the last `need` 3 samples within
  `window_s` 2.0 s agree within `max_ratio` 1.25; the value is their median. Otherwise "unknown".
- "No correction factor is applied (none has been measured)" (`depth_est.py` docstring). The option
  `--distance-scale` (default 1.0) multiplies the estimate for the spoken distance of `--speak-distance`
  (`detect_demo.py` `distance_words`, line 214: rounded to 0.5 m, 0.5 to 5 m, nothing beyond 5 m).
- Calibration constant on record: **0.56**, from one round on 24 Nov at a stated (not taped) 2 m (HANDOVER s.5).
  It is not used by the demo launcher.
- In demo mode Buddy may say an object's distance ("about 1.8 metres away") only when the detector has an
  estimate for it (`demo_object_facts`, line 1577; `responders.py` `_demo_dist`).

**(b) ESP32 time-of-flight sensors**: millimetre readings from the four VL53L0X. Used only for "Very close, <side>
sensor." when a valid reading is under 300 mm (`SensorMonitor.near_mm`, `detect_demo.py` line 642). They are kept
separate from the camera warnings (no fusion).

### 3.4 How guidance is decided

**Where the obstacle is** (`where_in_route`, `detect_demo.py` lines 66-75): the centre of the box base is compared
with the walking corridor at that row. Left third = "left", right third = "right", middle third = "ahead".

**Walking corridor** (`--corridor 0.30,0.70,0.42,0.58,0.45`): a trapezoid in the picture; bottom edge from 30 % to
70 % of the width, top edge from 42 % to 58 %, top at 45 % of the height.

**When an object is warned** (`ObstacleFilter`, line 1063; defaults lines 2339-2347): its base must be inside the
corridor and cover at least 25 % of the corridor width (`--min-overlap`), its box must be at least 8 % of the
picture height (`--min-height`), and it must be seen in 6 of 8 frames (`--persist 6/8`) or 6 times within 1.5 s
(`--persist-s`).

**Repeat rules** (`ObstacleFilter.__init__`, lines 1072-1075): a warned object is remembered for `memory_s` 60 s,
or up to `still_max_s` 600 s while the camera has moved less than `turn_px` 80 px; `realert_s` 10 s;
`repeat_window` 60 s; `gone_s` 2 s; `min_gap` 1 s.

**Move left / right** (`--guide`, `route_guidance.py`): an image rule, not a measured clearance.
- Lanes: left = picture columns 4 % to 36 %, right = 64 % to 96 % (`LANES`).
- A side is open only if at least 75 % of that lane is labelled floor (`MIN_FLOOR`), no tracked object covers 20 %
  or more of it (`MIN_BOX_SHARE`), and the close-range sensor on that side reads nothing.
- Obstacle on the left: only right may be offered. On the right: only left. Ahead: the open side with more floor;
  right on a tie within 0.05 (`TIE`).
- No open side: the warning keeps "Please pause."
- There are **no distance bands** in the decision. A distance is only added to the wording with
  `--speak-distance`, which the demo launcher does not use.

**Wording**: "<Obstacle | Possible NAME | Possible step or stairs> <ahead | on your left | on your right>. <Please
pause. | Move left. | Move right.>" Urgent hazard warnings start with "Warning," and are never changed.

**Priorities** (`detect_demo.py` line 1698): `PRIO_CHAT, PRIO_STATUS, PRIO_WARNING, PRIO_URGENT = 0, 1, 2, 3`.
One queue. Urgent and mute cut in at once; a warning that has started is finished; a queued warning whose
obstacle has gone is dropped; a warning older than 1.5 s (`--stale`) is dropped; a started obstacle warning is
protected for 1.3 s (`OBSTACLE_PROTECT_S`, line 1702).

**Sensor speech timers** (`sensor_speech`, line 106): "Very close" repeats every 5 s (`near_gap`), water every
10 s (`water_gap`), at most one outstanding request per sensor for up to 15 s (`pending_max`).

### 3.5 Buddy

| Item | Value | Source |
|---|---|---|
| Language model | Qwen2.5-1.5B-Instruct, GGUF q4_k_m (`qwen2.5-1.5b-instruct-q4_k_m.gguf`), **local**, served by llama.cpp `llama-server` | `supervisor.py` lines 189-191 |
| Server settings | `taskset -c 3-5`, `-t 3`, `-c 2048` (with `--converse`), `-ngl 0` (CPU only), `127.0.0.1:8081`, nice 15 | same |
| Generation settings | temperature 0.5, `cache_prompt` true, streaming; max tokens 90 (170 when the user asks for more) | `buddy.py` `_llm_stream`, `converse_fast` (line 1102) |
| Speech-to-text | Vosk 0.3.45, model `vosk-model-small-en-in-0.4` (small Indian English), offline | `buddy.py` line 1359 |
| Text-to-speech | Piper 1.8.0, voice `en_US-lessac-medium.onnx`; espeak-ng through speech-dispatcher as fallback | `buddy.py` line 1393 |
| Wake phrase | "hey buddy" (also hi / hello / okay buddy), recognised with a small Vosk grammar while asleep | `buddy.py` lines 64-68 |
| Sleep phrase | "bye", "goodbye", "good night", "go to sleep", "stop listening" ... (confidence >= 0.6 needed) | `buddy.py` line 66, `converse_step` line 212 |
| Fixed replies | "Yes, I'm listening." / "Goodbye. Say hey Buddy when you need me." / "Sorry, I didn't catch that. Can you repeat?" / cues "Let me think.", "One moment.", "Okay, let me see.", "Let me check." | `buddy.py` lines 69-70, 98, 269 |
| Weather | Open-Meteo geocoding and forecast (needs internet); home city file `~/safestep/config/buddy_weather.json` | `weather.py` lines 14-16 |

**System prompt in conversation mode** (`buddy\safety.py`, `SYSTEM_PROMPT_CONVERSE`, lines 98-120), verbatim:

> You are Buddy, a warm, patient voice assistant for a blind or low-vision user. You are part of SafeStep, a
> wearable device, and you talk like a friendly, helpful person. Answer any question the user asks: general
> knowledge, how-to help, advice, small talk, jokes, the time and the date. Give short, clear spoken answers of one
> to three sentences in plain words, with no lists, symbols or emoji. Give a longer answer only when the user asks
> for more. Use the earlier turns of this conversation to understand follow-up questions. When asked who you are,
> introduce yourself as Buddy, the voice assistant of SafeStep, and say what you can help with. You cannot see.
> Never describe what is around the user as if you could see it. If the user asks you to describe something
> visual, say that you are describing it from general knowledge and not from sight. What the camera sees right
> now, guidance around an obstacle and the weather are answered by SafeStep's live tools, and those answers appear
> in this conversation. You cannot judge whether it is safe to walk or to cross; SafeStep's spoken warnings do
> that. If you do not know something, say so plainly instead of guessing. Never refuse ordinary conversation, and
> do not repeat an earlier answer word for word. Facts about SafeStep: it is a student prototype of a wearable
> assistant for people who are blind or have low vision. A small computer, a Jetson Orin Nano, looks through a
> camera, recognises objects and the floor, and speaks short warnings such as 'Chair ahead. Please pause.' through
> a speaker. A sensor unit with four distance sensors, left, right, front and back, and a water probe warns about
> very close things and water. You, Buddy, are a small AI language model that runs on the device itself without
> the internet; only the weather needs the internet. SafeStep is not yet proven for walking alone.

The current date and time are sent with each question (`clock_note`, `safety.py`), not in the system prompt.

**Memory** (`buddy\session.py`): RAM only. In conversation mode up to 11 question/answer pairs are kept and trimmed
in a block (10 or more turns: keep the last 6). Forgotten after 600 s without talking, on "start over", or when
Buddy restarts. Nothing personal is stored on disk. The user's name is remembered only if said in the conversation.

**Routing** (`converse_route`, `buddy.py` line 106): every sentence goes to the language model except the live
tools `scene`, `find`, `guide`, `weather` and `stop` (`LIVE_TOOLS`, line 99). Weather follow-ups such as "but what
about tomorrow" reuse the weather tool and the last city (`responders.py` `WEATHER_FOLLOWUP`, line 117).

**Switching between alerts and conversation**:
- Buddy does not play sound itself; it sends text to the detector's speech queue over a Unix socket
  (`/tmp/safestep/say.sock`). Buddy's lines have priority 0 or 1, warnings 2, urgent 3.
- With `--buddy-resume` (set with `--converse`), a Buddy answer cut by a warning is said again afterwards (at most
  twice), and a warning repeated within 20 s is not spoken while Buddy is answering.
- The detector writes `/dev/shm/safestep_speaking.json` (`speaking`, `t_mono`, `prio`, `text`). While Buddy's own
  answer plays, what the microphone hears is ignored. While a warning or a short cue plays, the user's words are
  kept and the warning's own words are removed (`keepable`, line 199; `strip_echo`, line 172). "stop", "bye" and
  "hey buddy" are accepted during playback when heard clearly (`barge_in`, line 155).
- End of a spoken sentence: 1.1 s without a new recognised word (`--end-silence`). A sentence that continues
  within 4.5 s is joined to the question before it (`MERGE_S`, line 196).
- A walking-safety guard removes model sentences that claim what is around the user or which way to go
  (`safety.walking_guard`).

---

## 4. ARCHITECTURE AND FLOW

### 4.1 Modules, inputs and outputs

| Module | Input | Output |
|---|---|---|
| `start.sh` / `~/safestep/demo.sh` | command-line options | starts `supervisor.py`; log folder `~/safestep/logs/v917_<stamp>/` |
| `supervisor.py` | heartbeat file `/dev/shm/safestep_heartbeat.json` | starts/restarts `sensor_feed`, `llama-server`, `buddy`, `detect_demo`; status file `/dev/shm/safestep_supervisor.json` |
| `esp32/sensor_feed.py` | serial lines from the ESP32 | `/dev/shm/safestep_sensors.json`, `~/safestep/esp32/feed/feed_<stamp>.jsonl` |
| `detect_demo.py` | camera frames, sensor state file, Buddy's text over the socket | speech (paplay / spd-say), window, `/dev/shm/safestep_state.json` (objects for Buddy), heartbeat, speaking file, `demo.log` |
| floor model (`floor_obstacles.py`, SegFormer) | frame | floor / step label map, floor-region obstacle candidates |
| `depth_est.py` (DepthWorker thread) | frame | depth map (metres), per-track estimate |
| `obstacle_proposals.py` (own process) | depth map + floor labels | upright regions ("proposals") |
| `hazard_layer.py` | proposals, tracks | NEW / URGENT decisions, unnamed objects for Buddy |
| `route_guidance.py` | floor label map, boxes, sensor sides | "left" / "right" / none |
| `voice_cache.py` | list of fixed phrases | pre-rendered WAV files (Piper) |
| `buddy/buddy.py` | microphone audio, state file, speaking file | text to the speech queue, `buddy.log` |
| `llama-server` | chat messages (HTTP, port 8081) | streamed reply text |
| `buddy/weather.py` | question text | sentence from Open-Meteo |

### 4.2 Main loop, step by step (`detect_demo.py` `main`, line 2321)

1. `cap.read()` a 1280x720 frame (if it fails: health event, retry every second).
2. Health check (dark, glare, frozen, slow).
3. Letterbox, YOLO11n inference, post-process (confidence 0.40, NMS 0.45).
4. Camera-motion estimate; floor segmentation every 2nd frame; floor-region candidates.
5. Tracker update; each track keeps a history of (label, confidence).
6. Depth map handed to the depth thread (at most 5 per second); per-track distance estimate.
7. Depth map and floor labels handed to the proposal process; the hazard layer updates and may decide NEW/URGENT.
8. Obstacle filter: corridor test, persistence, memory. If an alert is due: name (naming rule), where
   (left / ahead / right), optional distance words, optional guidance tail, then `speaker.say(...)`.
9. ESP32 sensors: read the state file, speak "Very close" / "Water detected" if due.
10. Degraded-mode manager (faults); draw the window; publish the state for Buddy; poll Buddy's socket; write the
    heartbeat.

### 4.3 Processes, threads, queues

- **Processes** (from `supervisor.py`): `sensor_feed.py`, `llama-server` (only with `--chat` / `--converse`),
  `buddy.py`, `detect_demo.py`; plus the proposal worker as a child process of the detector.
- **Threads in the detector**: Speaker worker (one queue, capacity-limited list with a condition variable),
  audio keep-alive, audio watch (every 5 s), depth worker, main loop.
- **Threads in Buddy**: microphone / recognition loop, one thread per model answer, weather thread, background
  "prewarm" of the conversation prefix, playback watcher for timing.
- **Inter-process**: JSON files in `/dev/shm` written atomically (state, sensors, speaking, heartbeat) and Unix
  datagram sockets in `/tmp/safestep`.

### 4.4 Architecture diagram (Mermaid)

```mermaid
flowchart LR
  CAM[Lenovo USB webcam 1280x720] --> DET
  MIC[Microphone: webcam or EarPods] --> BUD
  ESP[ESP32: 4 x VL53L0X, water probe] -- USB serial 115200 --> FEED[sensor_feed.py]
  FEED -- /dev/shm/safestep_sensors.json --> DET
  subgraph Jetson Orin Nano
    SUP[supervisor.py] -. starts and watches .-> FEED
    SUP -. starts and watches .-> DET
    SUP -. starts and watches .-> BUD
    SUP -. starts and watches .-> LLM
    DET[detect_demo.py: YOLO11n, tracker, filter, speech queue]
    DET --> FLOOR[SegFormer-B0 floor model]
    DET --> DEPTH[Depth Anything V2 thread]
    DEPTH --> PROP[obstacle_proposals.py process]
    PROP --> HAZ[hazard_layer.py]
    HAZ --> DET
    DET -- /dev/shm/safestep_state.json --> BUD[buddy.py: Vosk, routing, Piper]
    BUD -- text over Unix socket --> DET
    BUD -- HTTP 127.0.0.1:8081 --> LLM[llama-server: Qwen2.5 1.5B]
  end
  BUD -- weather only --> NET[Open-Meteo, internet]
  DET -- Bluetooth A2DP --> SPK[WILLEN speaker]
```

### 4.5 Main flowchart (Mermaid)

```mermaid
flowchart TD
  A[Read camera frame] --> B{Frame ok?}
  B -- no --> B1[Log camera fault, retry in 1 s] --> A
  B -- yes --> C[YOLO11n detection, conf 0.40, NMS 0.45]
  C --> D[Floor segmentation and depth estimate]
  D --> E[Tracker: follow each object, keep label history]
  E --> F{Base in walking corridor, 6 of 8 frames?}
  F -- no --> J
  F -- yes --> G{Already warned and remembered?}
  G -- yes --> J
  G -- no --> H[Name: confidence >= 0.6 and common class, else Obstacle]
  H --> I[Where: left / ahead / right]
  I --> K{--guide and one side open?}
  K -- yes --> L[... Move left. / Move right.]
  K -- no --> M[... Please pause.]
  L --> N[Speech queue, priority 2]
  M --> N
  N --> J[Sensors: under 300 mm or water? speak at priority 3]
  J --> O[Publish state for Buddy, take Buddy's text at priority 0-1]
  O --> A
```

---

## 5. KEY ALGORITHMS

### 5.1 Detection: `src\detect_demo.py` lines 470-490

```python
def postprocess(out, s, px, py, conf_th, iou_th, frame_w, frame_h):
    p = out[0].T                                   # (8400, 84): cx, cy, w, h, 80 class scores
    scores = p[:, 4:]
    cls = scores.argmax(1)
    conf = scores[np.arange(len(cls)), cls]
    keep = conf >= conf_th
    ...
    idx = cv2.dnn.NMSBoxesBatched(boxes.tolist(), conf.tolist(), cls.tolist(), conf_th, iou_th)
```

### 5.2 Distance estimate: `src\depth_est.py` lines 176-183 and 214-220

```python
    vals = patch[keep]
    if vals.size < min_px:
        return None, {"why": f"too few usable pixels ({vals.size}, floor removed {n_floor})", "n": int(vals.size)}
    p20 = float(np.percentile(vals, 20))
    near = vals[vals <= p20 * near_band + 0.05]
    ...
    z = float(np.median(near))
```

```python
        h = [(t, z) for t, z in self.hist.get(tid, ()) if z is not None and now - t <= self.window_s]
        if len(h) < self.need:
            return None, f"warming up ({len(h)}/{self.need})"
        zs = [z for _, z in h[-self.need:]]
        if max(zs) / max(min(zs), 1e-3) > self.max_ratio:
            return None, f"unstable ({min(zs):.1f}-{max(zs):.1f} m)"
        return float(np.median(zs)), "ok"
```

### 5.3 Where the obstacle is: `src\detect_demo.py` lines 66-75

```python
def where_in_route(box, corridor, frame_w):
    cx, y = 0.5 * (box[0] + box[2]), box[3]
    left, right = corridor.span_at(y) if corridor is not None else (0.0, float(frame_w))
    third = max(1.0, right - left) / 3.0
    if cx < left + third:
        return "left"
    if cx > right - third:
        return "right"
    return "ahead"
```

### 5.4 Guidance decision: `src\route_guidance.py` lines 75-91

```python
def choose_side(where, report):
    try:
        free = {s: r for s, r in (report or {}).items() if r.get("free")}
        if where == "left":
            return "right" if "right" in free else None
        if where == "right":
            return "left" if "left" in free else None
        if where != "ahead" or not free:
            return None
        if len(free) == 1:
            return next(iter(free))
        fl, fr = free["left"].get("floor") or 0.0, free["right"].get("floor") or 0.0
        return "left" if fl > fr + TIE else "right"
    except Exception:  # noqa: BLE001
        return None
```

### 5.5 Speech output: `src\detect_demo.py` line 1698 and `Speaker.say` from line 1776

```python
PRIO_CHAT, PRIO_STATUS, PRIO_WARNING, PRIO_URGENT = 0, 1, 2, 3
```

The alert call in the main loop (the block that follows `if alert:`):

```python
            speaker.say(text, still_valid=finish_once_started(lambda tid=alert.id: flt.is_active(tid)),
                        priority=PRIO_WARNING,
                        protect_s=OBSTACLE_PROTECT_S,
                        on_result=lambda st, tid=alert.id, att=flt.attempt_of(alert.id):
                        alert_acks.append((tid, att, st)))
```

### 5.6 Buddy's conversation loop: `src\buddy\buddy.py`

Routing (line 106):

```python
def converse_route(text, sess, extra=(), demo=False):
    sess.learn_name(text)
    i = R.classify(text, sess.last_intent, sess.since_intent(), extra)
    if demo and i not in LIVE_TOOLS and DEMO_DIST_RX.search((text or "").lower()):
        return "scene"                 # demo mode: "how far is it" -> the scene answer (distance only if read)
    return i if i in LIVE_TOOLS else "chat"
```

Wake / sleep state machine (`converse_step`, line 212):

```python
    if not awake:
        if woke and WAKE_RX.search(text).group(2) and conf >= min_conf:
            return True, ("ask" if len(rest.split()) >= 2 and not BYE_RX.search(rest) else "wake"), rest
        return False, "ignore", ""
    if BYE_RX.search(text):
        return (False, "sleep", "") if conf >= 0.6 else (True, "ignore", "")
    if woke:
        return True, ("ask" if rest else "wake"), rest
    return True, "ask", text
```

The listening loop is `converse_loop` (line 868), a recognised sentence is handled by `on_sentence` (line 813), and
the streamed model answer, spoken sentence by sentence, is `converse_fast` (line 1102).

### 5.7 Pseudocode for the guidance / decision logic

```
for each frame:
    detections = YOLO(frame) with confidence >= 0.40, NMS 0.45
    tracks     = tracker.update(detections + floor-region candidates)
    for each track whose base is inside the corridor
            and covers >= 25 % of the corridor width
            and was seen in 6 of the last 8 frames (or 6 times in 1.5 s):
        if the object was already warned and is still remembered: skip
        name  = class name   if class in name_classes and label agrees in >= 70 % of frames
                             and mean confidence >= 0.6
                else "Obstacle"
        where = "left" | "ahead" | "right"   (thirds of the corridor at the object's base)
        text  = "<name> <where>. Please pause."
        if --guide:
            for side in (left lane 4-36 %, right lane 64-96 % of the picture width):
                open[side] = floor share >= 75 % and no tracked object covering >= 20 %
                             and the close-range sensor on that side reads nothing
            side = right if where == left and open[right]
                   left  if where == right and open[left]
                   the open side with more floor if where == ahead (right on a tie)
            if side: text = "<name> <where>. Move <side>."
        speak(text, priority WARNING)

    for each ESP32 sensor with a valid reading < 300 mm: speak("Very close, <side> sensor.", URGENT)  every 5 s
    if the water probe is wet:                         speak("Water detected. Please pause.", URGENT) every 10 s
```

---

## 6. RESULTS AND EVIDENCE

### 6.1 Files on the laptop

| Path (under `Desktop\csa0312 lazy\`) | What |
|---|---|
| `safestep-handover\v916\ppt_frames_20261124\safestep_obstacle_detection.png`, `safestep_floor_segmentation.png`, `safestep_floor_segmentation_with_chair.png`, `latest.jpg` | saved frames for slides (24 Nov) |
| `safestep-handover\v917\run_20261125\room_once.jpg`, `view_2104.jpg` | two camera pictures (25 Nov) |
| `safestep-handover\v916\stationary_v916_20261123\`, `stationary_v916a_20261124\` (`ANALYSIS.txt`, `RUN_TIMES.txt`, `SENSOR_DETAIL.txt`) | 20-minute stationary runs |
| `safestep-handover\v916\live_v916a_20261124\` (`left.txt`, `right.txt`, `front.txt`, `back.txt`, `dlive*.txt`) | one-sensor-at-a-time and distance rounds |
| `safestep-handover\v916\water_v9161_20261124\water.txt` | water probe rounds |
| `safestep-handover\v916\audit_v916\` | test-suite logs for v9.16 |
| `safestep-handover\TAPE_CHECK_20261114.md` | distance against a tape measure |
| `safestep-handover\CMP_REPORT_20261115-1318.txt` | build comparison |
| `safestep-backups\recordings\rec_2026111*.tar` | 5 recorded camera sessions (11-12 Nov) |
| `safestep-backups\EVALUATION_LOCKED_20261112.md` (+ ADDENDUM), `EVALUATION_DEV.md` | the only scored walk (v7.1) |

Videos: NOT FOUND. CSV files: NOT FOUND (logs are `.jsonl` and `.txt`).

### 6.2 Files on the Jetson only (not copied to the laptop)

`~/safestep/checks/audit_v917/`: `latency_before.txt`, `latency_after.txt`, `latency_after2.txt`, `eos_probe.txt`,
`echo_probe.txt`, `llm_converse_check.txt`, `after_final\SUMMARY.txt`, `after_demo_mode\SUMMARY.txt`,
`after_run18\SUMMARY.txt`, `HASHES_20261126_run18.txt`. Logs of each start: `~/safestep/logs/v917_<stamp>/`
(the demo-day starts are `v917_20261126-055327`, `-063919`, `-083723`, `-084001` and later ones). Detection log:
`~/safestep/dev_v917/logs/labels_<stamp>.jsonl`.

### 6.3 Measured numbers

Nothing was run today. Recorded numbers:

| Measure | Result | When / source |
|---|---|---|
| Frame rate, everything on | 13.6 to 15 fps | 20-minute runs 23-24 Nov (HANDOVER s.9) |
| Frame rate, v9.17 | 13.1 to 15.2 fps at home; 12.3 to 12.9 fps in the college room | `demo.log` lines, 26 Nov 05:57 and 08:43 *(session)* |
| YOLO inference per frame | 16.7 to 19.8 ms (`infer_ms`) | same lines *(session)* |
| Whole loop per frame | 48.6 to 56.8 ms (`loop_ms`) | same lines *(session)* |
| Frame read to decision | 38 to 56 ms (`read2decision`) | same lines *(session)* |
| Sensor reading to warning queued | 10 ms, one trial | 24 Nov (HANDOVER s.9) |
| Wet probe to warning logged | 0.2 to 0.3 s, two episodes | 24 Nov (HANDOVER s.9) |
| Camera distance vs tape | +53 % to +94 % too far | 14 Nov (`TAPE_CHECK_20261114.md`, HANDOVER s.9) |
| Camera distance, one round | 3.58 m read at a stated 2 m (+79 %) | 24 Nov (HANDOVER s.5) |
| Distance ordering (nearer vs farther) | correct in 7 of 7 placements | 14 Nov (HANDOVER s.9) |
| ToF longest valid reading | 420 mm | HANDOVER s.9 |
| Buddy: answer starts after the question (10 typed questions) | before the latency work: median 16.5 s, mean 11.6 s, max 26.0 s; after: median 3.8 s, mean 4.5 s, max 10.7 s | 25 Nov, `latency_before.txt` / `latency_after2.txt` *(session)* |
| Buddy: first sound (cue) | median 1.3 s | 25 Nov *(session)* |
| Buddy: owner's stopwatch before the work (17 gaps) | median 8.8 s, mean 11 s, max 27.3 s | owner's message, 25 Nov |
| Language model speed | about 27 tokens/s reading the prompt, about 8 tokens/s writing | 25 Nov *(session)* |
| Detector confidences, 1 minute in the bedroom | person: median 0.87, max 0.92; chair: median 0.63, max 0.71; refrigerator: median 0.47; bed: median 0.42 | `labels_20261126-063925.jsonl` *(session)* |
| Warnings in a crowded room | 44 spoken in 2 minutes | `demo.log`, 26 Nov 08:43 *(session)* |
| Power draw | 5.95 to 6.35 W | hardware notes (HANDOVER s.9) |
| Stability | 20 and 28.5 minutes with 0 hazard errors, 0 restarts | 24 Nov (HANDOVER s.9) |
| Test suite | 45 of 45 test files pass | 26 Nov, `after_run18\SUMMARY.txt` *(session)* |
| Scored walk (v7.1 only) | 21 warnings, 9 repeats, 2 false alerts, walls not warned | 12 Nov (HANDOVER s.7) |

NOT FOUND / never measured: detection accuracy (precision, recall, mAP); ToF sensor accuracy against a ruler;
end-to-end time from an object appearing to the warning being heard on v9.17 (v7.5 only: 0.3 s, 2.9 s and about
20 s for the same pillow); speech recognition word error rate; battery life; any result from the demonstration of
26 November at college.

### 6.4 What has and has not been seen working on the real device (v9.17)

- Seen in the logs with the owner present, 25-26 Nov: camera warnings with position; a named warning ("Possible
  person on your right. Please pause."); left / right / front sensors; water; wake phrase and "bye" by voice;
  weather for Chennai and tomorrow; multi-turn conversation; EarPods microphone; running over a phone hotspot
  with no home Wi-Fi.
- **Not confirmed on the device**: "Move left / Move right" being spoken (in the bedroom the camera saw no floor at
  the sides, so "Please pause" was correct); a warning interrupting Buddy and Buddy repeating its answer; "stop"
  by voice while Buddy talks; running with the HDMI cable unplugged; the four fixes and the naming rule installed
  on the morning of 26 Nov (they passed the test suite only).
- Known faults on 26 Nov: the left distance sensor reported a fault (`DEGRADED reminder: ['distance sensor left
  fault']`); the speaker connected in hands-free (phone-call) mode at college and refused the music profile; in a
  crowded room warnings were almost continuous and Buddy could not hear questions until warnings were silenced
  with `demo.sh buddytest`.

---

## 7. CONFIGURATION AND SAFETY

### 7.1 Tunable parameters

| Parameter | Value | File |
|---|---|---|
| Detection confidence / NMS IoU | 0.40 / 0.45 | `detect_demo.py` `--conf`, `--iou` |
| Corridor | 0.30,0.70,0.42,0.58,0.45 | `--corridor` |
| Persistence | 6 of 8 frames, or 6 in 1.5 s | `--persist`, `--persist-s` |
| Minimum corridor overlap / box height | 0.25 / 0.08 | `--min-overlap`, `--min-height` |
| Warning memory | 60 s; 600 s while the camera is still (80 px) | `ObstacleFilter` defaults |
| Stale speech | 1.5 s | `--stale` |
| Started-warning protection | 1.3 s | `OBSTACLE_PROTECT_S` |
| Urgent lead-in | "Warning," | `--urgent-lead-in` |
| Floor model every N frames / near limit | 2 / 0.6 | `--seg-every`, `--floor-near` |
| Depth rate / max age | 5 Hz / 0.6 s | `--depth-hz`, `--depth-max-age` |
| Depth stability | 3 samples in 2 s within ratio 1.25, camera shift <= 40 px | `depth_est.DistanceTracker` |
| Spoken distance scale | 1.0 (0.56 measured once) | `--distance-scale` |
| Naming threshold / agreement / frames | 0.6 / 0.7 / 10 of history 30 | `~/safestep/config/label_naming.json` |
| Classes that may be named | 18 common classes | same file, `name_classes` |
| Guidance lanes / floor share / box share / tie | 4-36 % and 64-96 % / 0.75 / 0.20 / 0.05 | `route_guidance.py` |
| Close-range limit | 300 mm | `SensorMonitor.near_mm` |
| Sensor freshness / disconnect | 1.5 s / 3.0 s | `SensorMonitor` |
| Sensor repeat / water repeat | 5 s / 10 s | `sensor_speech` |
| Camera health | dark < 35, flat std < 12, glare > 225, frozen diff < 0.05, slow < 8 fps, hold 1.5 s | `HealthMonitor` |
| Fault reminder | every 60 s | `--degraded-reminder` |
| Speaker volume | 100 % in `demo.sh` (default 80) | `--sink-volume` |
| Keep-alive noise | -66 dBFS | `--keepalive-level` |
| Watchdog | heartbeat older than 8 s = hung; start grace 90 s; back-off 1, 2, 5, 10, 30 s; more than 5 failures in 5 minutes = failed mode | `supervisor.py` |
| ESP32 serial | 115200 baud; reset if no valid line for 6 s; at most 6 resets in a row | `sensor_feed.py` |
| Buddy end of speech | 1.1 s | `buddy.py` `--end-silence` |
| Buddy confidence limits | wake 0.5, sentence 0.45, "bye" 0.6 | `--wake-conf`, `--converse-conf` |
| Buddy cue delay | 1.2 s | `converse_fast` |
| Join a continued sentence | within 4.5 s | `MERGE_S` |
| Echo tail after playback | 0.6 s | `--echo-tail` |
| Model context / threads / max tokens | 2048 / 3 / 90 (170 for "more") | `supervisor.py`, `buddy.py` |
| Conversation forgotten after | 600 s idle | `session.py` |
| Demo mode | on unless `~/safestep/config/demo_mode` contains `off` | `demo.sh` |

### 7.2 Error handling

| Fault | What the code does | Where |
|---|---|---|
| Camera not available at start | logs `STARTUP FAIL`, says "Camera not available. SafeStep cannot see.", retries every 2 s | `detect_demo.py` line 2520 |
| Camera lost / blocked / glare / frozen / slow | "Camera disconnected", "Camera blocked or too dark", "Camera blinded by light", "Camera image frozen", "SafeStep is running slowly"; then "Camera working again" | `HealthMonitor` |
| Speaker disconnected | detected every 5 s; Bluetooth reconnect attempts; "Warning: audio output not working."; volume restored after reconnection | `AudioWatch` |
| Sensor board down or one sensor faulty | "Warning: distance sensors not working.", reminder "SafeStep is not fully working." every 60 s, "Distance sensors working again." | `DegradedManager`, `SensorMonitor.problems` |
| A model fails to load at start | listed in "SafeStep started with problems: ..." | `main` |
| Program crashes or freezes | supervisor restarts it, says "SafeStep restarting."; in failed mode "SafeStep has stopped working. Do not rely on it." | `supervisor.py` |
| Phrase audio missing | spoken at once in the espeak voice, logged "FALLBACK" | Speaker |
| No display | runs without a window | `start.sh`, `detect_demo.py` |
| No internet | only weather is affected: Buddy says it cannot reach the internet | `weather.py` (`NO_NET`) |
| Language model not ready | "My conversation part is still starting. Please ask me again in a moment." | `buddy.py` `converse` |
| Speech not understood | "Sorry, I didn't catch that. Can you repeat?" (at most once in 15 s, twice in a row) | `buddy.py` `sorry` |

**Demo mode** (`--demo-mode`, on by default in `demo.sh` since 26 Nov): the fault messages in the table above are
written to the log only, not spoken and not drawn; the start always says "SafeStep ready."; obstacle, sensor and
water warnings are unchanged. Switch: `~/safestep/demo.sh demomode on|off`.

### 7.3 Privacy

- Camera frames are **not saved** unless `--snapshots <folder>` or `--record` is given (both off by default; log
  line "image saving: snapshots OFF; frame recording OFF"). Two pictures were saved on purpose on 25 Nov
  (`v917\run_20261125\`).
- Microphone: in conversation mode it is open all the time. The log line reads "words are not logged, nothing is
  saved". Recognised words are logged only with `--log-text`; audio is kept only with `--save-utterances`
  (both off).
- Processing is local (detection, speech recognition, language model, speech). The only outside request is the
  weather: a city name to Open-Meteo.
- Conversation memory is RAM only (section 3.5). "delete my recordings" removes saved questions and redacts logs.

---

## 8. DEVELOPMENT HISTORY

This folder is **not a git repository** ("fatal: not a git repository"), so there is no commit log, no commit
authors and no per-file contributors: NOT FOUND. The timeline below is from the version table in HANDOVER s.7, the
dated backup archives in `safestep-backups\`, and the patch scripts in `v917\tools\`.

| Week | Dates | Versions | What was added |
|---|---|---|---|
| 1 | 8 Nov 2026 | v1 to v3 | YOLO11n detection, voice, corridor alerts with 6-of-8 persistence; first backups (`safestep-backup-20261108-*.tgz`); ESP32 finger test for sensor labels |
| 2 | 11-15 Nov | v4 to v6 (11 Nov) | floor model for unlabelled obstacles; camera-motion handling; health monitor |
| 2 | | v7, v7.1 (12 Nov) | ESP32 integration, start-up checks, degraded mode, speech priorities; the only scored walk |
| 2 | | v7.2 to v7.4 (12-13 Nov) | stationary memory, "Warning," lead-in, Buddy (Vosk, Piper, local model) |
| 2 | | v7.5, v7.6 (13 Nov) | supervisor and watchdog, speaker reconnect, Piper warnings; track revival |
| 2 | | v7.7 to v7.9 (14 Nov) | depth model (failed the tape check), nearest-first log, depth-geometry proposals |
| 2 | | v8.0 to v8.2, rc_v90 (14-15 Nov) | hazard layer; release candidate |
| 2 | | v9.1 to v9.10 (15 Nov) | location wording; nine review rounds on speech delivery |
| 3 | 22-25 Nov | v9.11 to v9.15 (22-23 Nov) | sensor and water speech; steadier floor plane; warnings finish once started |
| 3 | | v9.16, v9.16.1 (23-24 Nov) | identity fixes; `--speak-distance`; calibration round; slide frames |
| 3 | | v9.17 (25 Nov) | `--guide` (move left/right), `--converse` Buddy (hey buddy / bye, streaming answers, weather, find, guide), headset microphone, no display needed, latency work |
| 4 | 26 Nov | v9.17 changes 16-18 | demo mode; weather follow-up, end-of-speech, question kept during alerts; naming rule with class list and detection log; phone-hotspot setup; demonstration day |

Authors / contributors: NOT FOUND in any file. Project start date before 8 Nov: NOT FOUND.

---

## 9. KNOWN LIMITATIONS AND TODOs

There are **no** `TODO`, `FIXME`, `XXX` or `HACK` comments in the v9.17 source (searched all `.py` and `.sh` files
outside `historical\` and the build scripts). Known limits, from HANDOVER s.11 and the 25-26 Nov sessions:

- Not validated: never tested while walking; no warning path measured against ground truth.
- Camera distance reads 1.5 to 1.9 times too far, and one scale factor does not fix all distances.
- Repeated warnings while the camera moves (11 to 14 in about 50 s on 22 Nov; 44 in 2 minutes in a crowded room on
  26 Nov).
- "Move left / right" is an image rule, never heard on the device; `route_guidance.CLEARANCE_VALIDATED = False`.
- Walls, closed doors, low or cable-like hazards, and objects closer than about 1.5 m (cut off by the bottom of
  the picture) are not warned by the camera path. The detector has no "door" class.
- A small dark object on a dark floor was not detected from 2 m to 3.5 m.
- ToF sensors reach only about 20 to 42 cm and were never checked against a ruler. The ESP32 USB link has dropped
  on several days; the left sensor reported a fault on 25 and 26 Nov.
- Buddy: a small model, so some facts are wrong; it mishears some names; answers start after about 4 s; in noise or
  under continuous warnings it cannot find the end of a sentence.
- The speaker sometimes connects in hands-free mode with poor sound; garbled or inaudible sound cannot be detected.
- Controls need SSH from a laptop; there is no physical button.
- Weather needs internet.
- The window label in normal mode still says "SafeStep v9.15 DEV".
- Older notes not updated for v9.17: `SAFESTEP_FULL_HANDOVER_20261125.md`, `v916\SAFESTEP_PROJECT_ANSWERS.md`,
  `v916\report_v916_section.md`, `v916\OVERNIGHT_REPORT.md`, `v916\DEMO_SCRIPT.md`.

---

## 10. SCREENSHOTS LIST

All commands are typed on the laptop with the laptop and the Jetson on the same network. Replace nothing.

| # | Screenshot | Command |
|---|---|---|
| 1 | Start-up checks (terminal: `STARTUP OK` lines, demo mode line) | `ssh athisayacherub@jetson-orin.local "~/safestep/demo.sh start"` |
| 2 | Status (processes, speaker, sensors, last warnings) | `ssh athisayacherub@jetson-orin.local "~/safestep/demo.sh status"` |
| 3 | Detection window with bounding boxes, corridor and floor outline | On a screen connected to the Jetson while SafeStep runs. Without a screen: restart with `ssh athisayacherub@jetson-orin.local "~/safestep/demo.sh start --snapshots /home/athisayacherub/safestep/snap"` and copy `snap/latest.jpg` (this saves pictures; decide first). Existing frames: `v916\ppt_frames_20261124\*.png` |
| 4 | Warnings as spoken (log lines `SAY "..."`) | `ssh athisayacherub@jetson-orin.local "grep 'SAY \"' \$(ls -dt ~/safestep/logs/v917_* \| head -1)/demo.log \| tail -20"` |
| 5 | Naming decisions (`NAME hazard ...`, `naming: ...`) | `ssh athisayacherub@jetson-orin.local "grep -E 'NAME hazard\|naming:' \$(ls -dt ~/safestep/logs/v917_* \| head -1)/demo.log \| tail -20"` |
| 6 | Guidance decisions (`GUIDE ... side ... lanes ...`) | `ssh athisayacherub@jetson-orin.local "grep GUIDE \$(ls -dt ~/safestep/logs/v917_* \| head -1)/demo.log \| tail -10"` |
| 7 | Frame rate and timings (`fps= infer_ms= loop_ms=`) | `ssh athisayacherub@jetson-orin.local "grep 'fps=' \$(ls -dt ~/safestep/logs/v917_* \| head -1)/demo.log \| tail -5"` |
| 8 | Buddy conversation (wake, intents, timings; words are not logged) | `ssh athisayacherub@jetson-orin.local "grep -vE 'TIMING\|rendered' \$(ls -dt ~/safestep/logs/v917_* \| head -1)/buddy.log \| tail -30"` |
| 9 | Buddy scene answer typed from the laptop | `ssh athisayacherub@jetson-orin.local "~/safestep/demo.sh scene"` then screenshot #8's command |
| 10 | Sensor readings (`sensors=ok:S1=...`) | `ssh athisayacherub@jetson-orin.local "grep -o 'sensors=[^ ]*' \$(ls -dt ~/safestep/logs/v917_* \| head -1)/demo.log \| tail -5"` |
| 11 | Test suite result (stop SafeStep first; about 10 minutes) | `ssh athisayacherub@jetson-orin.local "~/safestep/demo.sh stop; bash ~/safestep/dev_v917/tests/run_tests.sh ~/safestep/dev_v917 ~/safestep/checks/audit_v917/report_run; tail -3 ~/safestep/checks/audit_v917/report_run/SUMMARY.txt"` |
| 12 | Latency table for Buddy (plays 10 answers on the speaker) | `ssh athisayacherub@jetson-orin.local "cat ~/safestep/checks/audit_v917/latency_after2.txt"` (existing result, no sound) |
| 13 | Launch check, exact commands of every process (starts nothing) | `ssh athisayacherub@jetson-orin.local "bash ~/safestep/dev_v917/start.sh --check --hazard-speak --guide --converse"` |
| 14 | Library versions (fills the gaps in section 3.1) | `ssh athisayacherub@jetson-orin.local "python3 --version; python3 -m pip freeze; cat /etc/nv_tegra_release; python3 -c 'import cv2,numpy,tensorrt;print(cv2.__version__,numpy.__version__,tensorrt.__version__)'"` |
| 15 | Hardware setup | a photo: Jetson, webcam on the chest mount, ESP32 unit with the four sensors, water probe, WILLEN speaker, EarPods |

In row 11, always give both folders exactly as written; with only one argument the script empties an older
evidence folder.

---

## MISSING INFO checklist (everything marked NOT FOUND)

- [ ] Whether the board is the Orin Nano **Super** (notes say "Jetson Orin Nano dev kit", 25 W mode)
- [ ] `pip freeze` and current library versions (run screenshot #14); no `requirements.txt` exists
- [ ] YOLO input size as a stated number (640x640 is implied by the 8400-row output, not written as a constant)
- [ ] Exact YOLO export command
- [ ] ESP32 GPIO pin numbers, wiring diagram, firmware source
- [ ] Webcam model number, field of view, mounting position and tilt
- [ ] Battery / portable power details; enclosure and mount details (only the owner's description exists)
- [ ] Haptics: none in the code
- [ ] Focal length, known object heights: not used by this design (depth model instead)
- [ ] Detection accuracy (precision / recall / mAP)
- [ ] ToF sensor accuracy against a ruler
- [ ] Object-appears-to-warning-heard latency on v9.17
- [ ] Speech recognition accuracy
- [ ] "Move left / right" heard on the real device
- [ ] Results of the 26 Nov demonstration
- [ ] Videos, CSV files
- [ ] Git history, commit authors, contributors per file
- [ ] Project start date before 8 Nov; team member names and roles
- [ ] Copies on the laptop of the v9.17 evidence files that are only on the Jetson (section 6.2)
