#!/usr/bin/env python3
"""v7.5: SafeStep's warnings in the Piper voice (owner 2026-11-13: "Buddy's voice is more clear than this obstacle
alert"). Rule: a warning NEVER waits for rendering.
- Fixed phrases are rendered AHEAD of time by a separate worker process (no load on the detection process) and kept
  on disk (voice_cache/), so later starts are instant.
- A phrase that is not ready is spoken at once in the old espeak voice and rendered for next time.
- Loudness matched to the espeak voice as measured on the WILLEN monitor (RMS 1800, peak <= 50 %), as for Buddy.
Run as a script, it is the render worker: phrases on stdin (one per line), "OK <file>" on stdout."""
import hashlib
import os
import queue
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(HERE, "voice_cache")
VOICE = os.path.join(HERE, "buddy", "voices", "en_US-lessac-medium.onnx")
RMS, PEAK = 1800.0, 0.5
TAG = "lessac-medium|rms1800|v1"

COCO_NAMES = None   # filled by phrases() from detect_demo.COCO when available


def path_for(text, cache_dir=CACHE_DIR):
    h = hashlib.sha1(f"{TAG}|{text}".encode()).hexdigest()[:16]
    return os.path.join(cache_dir, f"{h}.wav")


def cached(text, cache_dir=CACHE_DIR):
    p = path_for(text, cache_dir)
    return p if os.path.isfile(p) else None


COMPONENTS = ("floor model", "distance sensors", "audio output")     # startup-check order in detect_demo
CAMERA_MSGS = ("Camera disconnected", "Camera blocked or too dark", "Camera blinded by light", "Camera image frozen",
               "SafeStep is running slowly")


def startup_text(failed):
    """detect_demo's start-up message for the failed components (in start-up order)."""
    return "SafeStep started with problems: " + "; ".join(failed) + "."


def unmute_text(names):
    """detect_demo's message when the voice is switched on while something is not working."""
    return "Voice on. SafeStep is not fully working: " + "; ".join(sorted(names)) + "."


def _subsets(items):
    out = [[]]
    for it in items:
        out += [o + [it] for o in out]
    return [o for o in out if o]


def phrases(coco=(), lead_in="Warning,"):
    """Every fixed phrase SafeStep can speak (warnings, urgent with lead-in, status, supervisor)."""
    urgent = ["Camera disconnected", "Camera blocked or too dark", "Camera blinded by light", "Camera image frozen",
              "Camera not available. SafeStep cannot see."] + \
             [f"Very close, {s} sensor." for s in ("left", "right", "front", "back")] + \
             ["Water detected. Please pause."]                                              # v9.11 C
    out = ["Obstacle ahead", "Possible step or stairs ahead"] + [f"Possible obstacle: {n}" for n in coco]
    # v9.1: location + pause wording (same rule as detect_demo.guidance_text)
    if lead_in:                                  # v9.2 F6: URGENT hazard decisions (never named) with the lead-in
        out += [f"{lead_in} Obstacle ahead. Please pause.", f"{lead_in} Obstacle on your left. Please pause.",
                f"{lead_in} Obstacle on your right. Please pause."]
    for subject in ["Obstacle", "Possible step or stairs"] + [f"Possible {n}" for n in coco]:
        out += [f"{subject} ahead. Please pause.", f"{subject} on your left. Please pause.",
                f"{subject} on your right. Please pause."]
    out += [f"{lead_in} {u}" if lead_in else u for u in urgent]
    out += ["SafeStep is running slowly", "Camera working again", "SafeStep ready.", "Voice on.",
            "SafeStep is not fully working.", "SafeStep restarting.", "SafeStep speed normal", "SafeStep has stopped working. Do not rely on it."]
    for comp in COMPONENTS:
        out += [f"Warning: {comp} not working.", f"{comp.capitalize()} working again."]
    # assembled messages (owner 2026-11-13: "Why can't we implement Buddy's voice for everything?")
    for sub in _subsets(COMPONENTS):
        out.append(startup_text(sub))                                  # start-up order kept
        for cam in (None,) + CAMERA_MSGS:
            out.append(unmute_text(sub + ([cam] if cam else [])))
    for cam in CAMERA_MSGS:
        out.append(unmute_text([cam]))
    seen, uniq = set(), []
    for p in out:
        if p not in seen:
            seen.add(p)
            uniq.append(p)
    return uniq


class VoiceCache:
    """In the demo: get(text) -> WAV path or None (then the caller uses espeak and the phrase is rendered)."""

    def __init__(self, prerender=(), cache_dir=CACHE_DIR, voice=VOICE, log=print, nice=10):
        self.cache_dir, self.voice, self.log = cache_dir, voice, log
        os.makedirs(cache_dir, exist_ok=True)
        self.q, self.pending, self.ok = queue.Queue(), set(), None
        self.rendered = self.fallbacks = 0
        self.nice = nice
        for t in prerender:
            self.request(t)
        threading.Thread(target=self._run, daemon=True).start()

    def request(self, text):
        if text and text not in self.pending and not cached(text, self.cache_dir):
            self.pending.add(text)
            self.q.put(text)

    def get(self, text):
        p = cached(text, self.cache_dir)
        if p is None:
            self.fallbacks += 1
            self.request(text)
        return p

    def peek(self, text):
        """Like get() without counting a fallback (used while a status message waits briefly)."""
        p = cached(text, self.cache_dir)
        if p is None:
            self.request(text)
        return p

    def _run(self):
        if not os.path.isfile(self.voice):
            self.ok = False
            self.log(f"Piper voice not found ({self.voice}): warnings stay in the espeak voice")
            return
        while True:
            text = self.q.get()                      # start the worker only when there is work
            try:
                w = subprocess.Popen(["nice", "-n", str(self.nice), sys.executable, "-u", os.path.abspath(__file__),
                                      self.cache_dir, self.voice], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True)
            except OSError as e:
                self.ok = False
                self.log(f"Piper worker failed to start ({e}); espeak voice used")
                return
            n = 0
            while text is not None:
                try:
                    w.stdin.write(text.replace("\n", " ") + "\n")
                    w.stdin.flush()
                    res = w.stdout.readline().strip()
                except (OSError, ValueError, BrokenPipeError):
                    res = ""
                if not res.startswith("OK"):
                    self.log(f"Piper render failed for {text!r} ({res or 'worker ended'}); espeak voice used")
                    self.ok = False
                    break
                self.ok, n = True, n + 1
                self.rendered += 1
                self.pending.discard(text)
                try:
                    text = self.q.get(timeout=5.0)  # idle 5 s -> stop the worker (frees ~150 MB)
                except queue.Empty:
                    text = None
            try:
                w.stdin.close()
                w.wait(timeout=5)
            except Exception:
                w.kill()
            if n:
                self.log(f"Piper voice: {n} phrase(s) rendered ({self.rendered} total, {len(self.pending)} waiting)")


def _worker(cache_dir, voice):
    import io
    import wave
    import numpy as np
    from piper import PiperVoice
    v = PiperVoice.load(voice)
    for line in sys.stdin:
        text = line.rstrip("\n")
        try:
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wf:
                v.synthesize_wav(text, wf)
            buf.seek(0)
            with wave.open(buf) as wr:
                rate = wr.getframerate()
                a = np.frombuffer(wr.readframes(wr.getnframes()), np.int16).astype(np.float32)
            g = min(RMS / (float(a.std()) or 1.0), PEAK * 32767 / max(1.0, float(np.abs(a).max())))
            out = np.clip(a * g, -32767, 32767).astype(np.int16)
            p = path_for(text, cache_dir)
            tmp = p + ".tmp"
            with wave.open(tmp, "wb") as ww:
                ww.setnchannels(1); ww.setsampwidth(2); ww.setframerate(rate); ww.writeframes(out.tobytes())
            os.replace(tmp, p)
            print(f"OK {p}", flush=True)
        except Exception as e:
            print(f"ERR {e.__class__.__name__}", flush=True)


if __name__ == "__main__":
    _worker(sys.argv[1], sys.argv[2])
