#!/usr/bin/env python3
"""v9.17 fix 4 (owner 25 Nov: wants to use a wired USB headset microphone instead of the webcam's).
buddy.py: in conversation mode Buddy listens on a plugged-in USB headset microphone when there is one, else on the
webcam microphone as before; it notices plugging / unplugging within about 5 s. Run: python tools/patch_run4.py"""


def sub(p, old, new, n=1):
    s = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
    assert s.count(old) == n, (p, old[:60], s.count(old))
    open(p, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))


b = "src/buddy/buddy.py"
sub(b, r'''def converse_step(awake, text, conf=1.0, min_conf=0.5):''', r'''def pick_mic(default, sources=None):
    """The microphone to listen on: a plugged-in USB headset when there is one (any USB input that is not the
    webcam), else `default` (the webcam). sources: lines of `pactl list short sources` (for tests). Never raises."""
    try:
        if sources is None:
            sources = subprocess.run(["pactl", "list", "short", "sources"], capture_output=True, text=True,
                                     timeout=4).stdout.splitlines()
        for line in sources:
            f = line.split("\t") if "\t" in line else line.split()
            name = f[1] if len(f) > 1 else ""
            if name.startswith("alsa_input.usb-") and "webcam" not in name.lower() and "camera" not in name.lower():
                return name
    except Exception:  # noqa: BLE001
        pass
    return default


def converse_step(awake, text, conf=1.0, min_conf=0.5):''')
sub(b, r'''                cmd = ["parec", "--format=s16le", "--rate=16000", "--channels=1", "--latency-msec=50"]
                if self.a.mic:
                    cmd.append(f"--device={self.a.mic}")
                p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                free = vosk.KaldiRecognizer(self.vosk_model, 16000)''', r'''                cmd = ["parec", "--format=s16le", "--rate=16000", "--channels=1", "--latency-msec=50"]
                mic = pick_mic(self.a.mic)
                if mic:
                    cmd.append(f"--device={mic}")
                log("CONVERSE microphone: " + ("USB headset " if mic != self.a.mic else "webcam ") + str(mic)[:70])
                mic_checked = time.monotonic()
                p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                free = vosk.KaldiRecognizer(self.vosk_model, 16000)''')
sub(b, r'''                    if self.recording.is_set():      # a push-to-talk recording owns the microphone words
                        continue
                    if self.awake != was_awake:''', r'''                    if time.monotonic() - mic_checked > 5.0:      # headset plugged in or pulled out?
                        mic_checked = time.monotonic()
                        if pick_mic(self.a.mic) != mic:
                            raise OSError("the microphone changed")
                    if self.recording.is_set():      # a push-to-talk recording owns the microphone words
                        continue
                    if self.awake != was_awake:''')
print("patched")
