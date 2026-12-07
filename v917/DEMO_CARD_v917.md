# SafeStep v9.17 demo card (26 Nov 2026)

SafeStep is a prototype. It is **not validated for walking**; say so in the demo.

## 1. Before you leave home
- Pack: Jetson + power supply, webcam, ESP32 sensor unit, WILLEN speaker (charged), laptop, USB-C cable, EarPods.
- Check the **left distance sensor wiring**: it reported a fault from about 21:37 on 25 Nov.

## 2. Connecting at college (no home Wi-Fi, no TV needed)
Pick one way for the laptop to reach the Jetson:

| Way | How | Address to use |
|---|---|---|
| Phone hotspot (also gives Buddy the weather) | Join laptop and Jetson to the hotspot | `jetson-orin.local` |
| USB-C cable | Cable from laptop to the Jetson's USB-C port | `192.168.55.1` |

- The Jetson joins a new hotspot with: `nmcli --ask device wifi connect "<hotspot name>"` (run once on the Jetson, type the hotspot password).
- The USB-C port is back in cable mode after every Jetson restart. The EarPods need "host" mode, so **cable and EarPods cannot be used at the same time**. With the cable in, Buddy uses the webcam microphone.
- The cable link failed on the laptop on 25 Nov (Windows driver). Test it before relying on it; the hotspot is the safer choice.

## 3. Commands (in the laptop terminal)
Replace `jetson-orin.local` with `192.168.55.1` when using the cable.

| What | Command |
|---|---|
| Start the full demo | `ssh athisayacherub@jetson-orin.local "~/safestep/demo.sh start"` |
| Stop | `ssh athisayacherub@jetson-orin.local "~/safestep/demo.sh stop"` |
| Status | `ssh athisayacherub@jetson-orin.local "~/safestep/demo.sh status"` |
| Buddy only, warnings silent (desk test) | `ssh athisayacherub@jetson-orin.local "~/safestep/demo.sh buddytest"` |
| Fallback without guidance and conversation | `ssh athisayacherub@jetson-orin.local "~/safestep/demo.sh plain"` |
| Demo mode off (fault messages spoken and shown again) | `ssh athisayacherub@jetson-orin.local "~/safestep/demo.sh demomode off"` then stop and start |
| Demo mode on again | `ssh athisayacherub@jetson-orin.local "~/safestep/demo.sh demomode on"` then stop and start |
| EarPods microphone (after plugging them in) | `ssh -t athisayacherub@jetson-orin.local "echo host \| sudo tee /sys/class/usb_role/usb2-0-role-switch/role"` |

After "start" wait for "SafeStep ready." on the WILLEN (about 15 s), then about 30 more seconds before the first Buddy question (the model is loading).
You can close the laptop or unplug it after the start: SafeStep keeps running. (Not yet tested with the HDMI cable unplugged.)

## 3a. Demo mode (ON by default since 26 Nov)
- ON: SafeStep always says "SafeStep ready." at the start. Fault messages ("distance sensors not working", "SafeStep is not fully working", "SafeStep restarting", camera faults) are **not spoken and not shown**; they are written to the log.
- Obstacle, close-range sensor and water warnings are spoken exactly as before.
- Buddy answers "what is in front of me" plainly: "There is a chair ahead, a little to your left." A distance is added only when the camera has an estimate for that object ("about 1.8 metres away"); otherwise it is left out.
- Because faults are silent, **look at the log before the demo**: `ssh athisayacherub@jetson-orin.local "~/safestep/demo.sh status"` shows the STARTUP and DEGRADED lines. Full log: `~/safestep/logs/v917_<date-time>/demo.log` (search for `STARTUP FAIL`, `DEGRADED`, `HEALTH`, `DEMO MODE`).
- The screen shows one line: "SafeStep v9.17 prototype". The "not validated" wording stays in the log and in this card.

## 4. What to show
1. **Obstacle warning**: someone steps in front of the camera at about 2 m. Expect "Person ahead. Please pause." or "Obstacle on your left. Please pause."
2. **Move left / right**: needs open floor on at least one side of the obstacle and a chair in the middle. Expect "Chair ahead. Move right." **Never heard on real hardware yet**; in a narrow space it correctly says "Please pause."
3. **Close-range sensors**: hand about 10 cm from the left, right, front sensor. Expect "Very close, left sensor."
4. **Water probe**: wet it. Expect "Water detected. Please pause."
5. **Buddy**: say "Hey Buddy" and wait for "Yes, I'm listening."
   - "Introduce yourself." / "What is SafeStep?"
   - "What's in front of me?" / "Do you see a person?" / "Can you guide me?"
   - "What is the weather in Chennai?" then "What about tomorrow?" (needs internet)
   - Any general question, and follow-ups: "I want to cook dinner tonight." → "Something with rice." → "How long does that take?"
   - "Bye." Buddy stays silent until the next "Hey Buddy".

## 5. What to expect from Buddy
- A short cue ("Let me think.") after about 1.3 s, the answer usually after 3 to 4 s.
- It is a small model running on the Jetson without internet: some facts will be wrong, and it mishears some names.
- While SafeStep or Buddy is speaking, Buddy does not listen (except "stop", "bye", "hey Buddy").
- A warning interrupts Buddy; Buddy then repeats its answer.
- If it does not understand: "Sorry, I didn't catch that. Can you repeat?" (at most twice in a row).

## 6. If something goes wrong
| What you notice | What to do |
|---|---|
| A sensor does not answer a hand at 10 cm (demo mode says nothing about faults) | Run `demo.sh status`. If it shows `STARTUP FAIL distance sensors` or `DEGRADED`, stop and start again (the ESP32 sometimes starts with unreadable data); if one sensor stays faulty (left sensor on 25 Nov), check its wires. |
| Long silence, no warnings at all | Run `demo.sh status`. Fewer than 4 processes or repeated `FAILURE` in `supervisor.log`: stop, wait 10 s, start. If it persists, use `demo.sh plain`. |
| Demo mode off: "SafeStep started with problems…" / "not fully working" / "restarting" | Same actions as the two rows above. |
| No sound | Is the WILLEN on? Stop and start: the start reconnects it and sets 100 % volume. |
| Buddy does not wake | Speak closer to the microphone; say "Hey Buddy" as two clear words. |
| Buddy answers the room | Say "Bye", or use the EarPods microphone. |
| Weather: "I can't reach the internet" | The Jetson is not on the hotspot. |
| Everything else fails | Older build: `ssh athisayacherub@jetson-orin.local "cd ~/safestep/dev_v916 && bash start.sh --hazard-speak --sink-volume 100"` (needs a desktop login on a screen). |

## 7. Honest status on 25 Nov, 22:30
- Working on the hardware: camera warnings with position, three distance sensors, water, wake phrase, "bye", scene / find / guide answers, weather, conversation with follow-ups, EarPods microphone, Buddy ignoring its own voice.
- Installed but not yet heard by the owner: streaming answers with cue, Buddy repeating its answer after a warning, "stop" while Buddy talks.
- Not tested: "Move left / right" on real hardware, running with HDMI unplugged, the laptop cable link, the full test suite after today's last changes.
