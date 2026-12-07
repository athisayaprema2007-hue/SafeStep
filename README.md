# SafeStep AI

A wearable obstacle-warning prototype for people who are blind or have low vision. A camera and a small computer
watch the path ahead and speak short warnings; a voice assistant called **Buddy** answers questions, all on the
device.

> **Status: student prototype (v9.17). Not validated for walking.** It has been tested at rest and in short indoor
> sessions only. Do not rely on it for safety.

Capstone project for CSA17 Artificial Intelligence, SIMATS Engineering.

## What it does

- **Sees obstacles.** A USB webcam feeds a Jetson Orin Nano. YOLO11n finds named objects, SegFormer-B0 marks the
  floor and steps, and Depth Anything V2 estimates depth. All three run as TensorRT FP16 engines.
- **Speaks a warning.** "Possible chair on your left. Please pause." An obstacle is named only when the detector is
  confident and the class is a common one; otherwise it is "Obstacle".
- **Suggests a side.** When the floor on one side looks open, the warning can end "Move left." or "Move right."
- **Senses very close things and water.** An ESP32 with four time-of-flight sensors and a water probe adds
  "Very close, left sensor." and "Water detected. Please pause."
- **Talks.** Say "Hey Buddy" and ask anything. Buddy uses offline speech recognition (Vosk), a local language model
  (Qwen2.5 1.5B through llama.cpp) and Piper for its voice. "What is in front of me?" and "Do you see a chair?" are
  answered from what the camera sees right now. Only the weather needs the internet.
- **Puts warnings first.** One speech queue with priorities: a warning interrupts Buddy, and Buddy continues
  afterwards.

## How it fits together

```mermaid
flowchart LR
  CAM[USB webcam] --> DET
  MIC[Microphone] --> BUD
  ESP[ESP32: 4 ToF sensors, water probe] -- USB serial --> FEED[sensor_feed.py]
  FEED --> DET
  subgraph Jetson Orin Nano
    SUP[supervisor.py] -. starts and watches .-> DET
    SUP -. starts and watches .-> BUD
    DET[detect_demo.py: detection, tracking, decisions, speech queue]
    DET --> HAZ[depth + hazard layer]
    HAZ --> DET
    DET -- scene state --> BUD[buddy.py: Vosk, routing, Piper]
    BUD -- text to speak --> DET
    BUD --> LLM[llama-server: Qwen2.5 1.5B]
  end
  DET -- Bluetooth --> SPK[Speaker]
```

## Hardware

| Part | Used here |
|---|---|
| Computer | Jetson Orin Nano developer kit (JetPack 6) |
| Camera | USB webcam, 1280x720 |
| Sensor unit | ESP32 with 4 x VL53L0X time-of-flight sensors, water probe, buzzer |
| Audio out | Bluetooth speaker |
| Audio in | webcam microphone or a USB-C wired headset |

## Repository layout

| Path | What |
|---|---|
| `v917/src/` | the v9.17 build: `detect_demo.py` (main program), `hazard_layer.py`, `depth_est.py`, `route_guidance.py`, `supervisor.py`, `buddy/`, `esp32/`, `tests/` |
| `v917/tools/` | the `demo.sh` launcher, patch scripts and timing probes used during development |
| `v917/DEMO_CARD_v917.md` | how to start it and what to show |
| `SAFESTEP_REPORT_DETAILS.md` | full technical details: models, thresholds, algorithms, measured results, limitations |

The trained model files, voices and TensorRT engines are not in this repository. Their sources are listed in
`SAFESTEP_REPORT_DETAILS.md`; engines must be built on the target Jetson.

## Measured so far

| Measure | Result |
|---|---|
| Frame rate with everything on | about 12 to 15 frames per second |
| Detection inference | about 17 to 20 ms per frame |
| Buddy: time until the answer starts | median 3.8 s (10 test questions) |
| Automated tests | 45 of 45 test files pass on the Jetson (26 Nov 2026) |

## Known limitations

- Not tested while walking; detection accuracy has not been measured.
- The camera's distance estimate read 53 % to 94 % too far in a tape-measure check, so distances are not relied on.
- "Move left / right" is an image rule about visible floor; it has not been confirmed on the real device.
- Walls, closed doors, very low objects and things closer than about 1.5 m are not warned by the camera.
- In a crowded room warnings become almost continuous.
- The close-range sensors reach about 20 to 42 cm.

More in section 9 of `SAFESTEP_REPORT_DETAILS.md`.

## Running it

The code expects a Jetson set up as described in `SAFESTEP_REPORT_DETAILS.md` (section 3). With that in place:

```
~/safestep/demo.sh start      # full demo: warnings, guidance, Buddy
~/safestep/demo.sh status
~/safestep/demo.sh stop
```

Tests (on the Jetson, with SafeStep stopped):

```
bash v917/src/tests/run_tests.sh <build folder> <new output folder>
```
