#!/usr/bin/env python3
"""SafeStep buddy (v7.4 DEV): push-to-talk voice companion, run as its OWN process.

Independence from obstacle warnings:
- Runs in a separate process (own CPU time, no shared Python lock with the demo), started at low
  priority by the launcher; the local language model runs in yet another low-priority, CPU-only process.
- It never speaks directly: it sends text to the demo, which queues it in the one Speaker at PRIO_CHAT
  (conversation) or PRIO_STATUS (command replies). Warnings and urgent messages interrupt it at once.
- If the buddy crashes or hangs, the demo keeps warning; the buddy's socket simply stops answering.

Input: push-to-talk events from the demo window (key t), command keys (r = repeat warning, i = status,
d = describe scene), or `buddy_ctl.py talk|repeat|status|scene|forget|delete-recordings` from a shell.
Voice commands: "stop", "repeat" (last answer), "repeat the warning", "say that simply", "start over",
"delete my recordings". Context of the last 6 turns is kept in RAM for this conversation only.
Speech recognition: Vosk (offline) if installed; otherwise voice is unavailable and it SAYS so.
Conversation: a local llama.cpp server (free, offline model) if running; otherwise it SAYS so.
Never states distances, never says a way is clear/safe, never gives walking directions: scene and safety
questions get fixed answers from SafeStep's state (responders.py), and safety.walking_guard() runs on EVERY
model reply in every filter mode, including "off".
"""
import argparse
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import responders as R          # noqa: E402
import safety                   # noqa: E402
from session import Session     # noqa: E402

LINK_DIR = "/tmp/safestep"


def ts():
    t = time.time()
    return time.strftime("%H:%M:%S", time.localtime(t)) + f".{int((t % 1) * 1000):03d}"


def log(msg):
    print(f"{ts()} {msg}", flush=True)


SIMPLER_ASK = "Please say your last answer again more simply, in one short sentence with everyday words."


def route(text, sess, extra=()):
    """Intent for a transcript, using the session for scene follow-ups. Also notes a name the user tells.
    v9.17: `extra` switches on the weather / find / guide intents (empty = routing exactly as before)."""
    sess.learn_name(text)
    if extra:
        return R.classify(text, sess.last_intent, sess.since_intent(), extra)
    return R.classify(text, sess.last_intent, sess.since_intent())


# --- v9.17 conversation mode (--converse, OFF by default; owner 2026-11-25) --------------------------------------
# The microphone stays open. Asleep, Buddy reacts only to "hey buddy"; awake, every sentence is a question for him
# until the user says "bye". Recognition is the same offline Vosk model; nothing is recorded or saved.
_re = __import__("re")
WAKE_RX = _re.compile(r"\b(hey|hi|hello|hay|hey there|okay|ok|a|the)\s+(buddy|body|bodie|buddie|birdie|buddies)\b|"
                      r"^(buddy|body)\b")
BYE_RX = _re.compile(r"\b(bye|goodbye|good bye|bye bye|see you( later)?|good night|go to sleep|stop listening|"
                     r"that'?s all|that is all)\b|^(ok(ay)? )?(by|buy)( by| bye| buy)?( buddy| body)?$")
WAKE_GRAMMAR = ["hey buddy", "hi buddy", "hello buddy", "okay buddy", "[unk]"]
WAKE_REPLY = "Yes, I'm listening."
BYE_REPLY = "Goodbye. Say hey Buddy when you need me."


def wake_split(text):
    """(woke, rest): 'hey buddy what is ahead' -> (True, 'what is ahead'); no wake phrase -> (False, text)."""
    m = WAKE_RX.search(text or "")
    if not m:
        return False, (text or "").strip()
    return True, (text[m.end():]).strip()


def pick_mic(default, sources=None):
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


SORRY = "Sorry, I didn't catch that. Can you repeat?"
LIVE_TOOLS = ("scene", "find", "guide", "weather", "stop")


DEMO_DIST_RX = _re.compile(r"\bhow (far|close|near)\b.*\b(it|that|this|chair|person|obstacle|thing|object|table|"
                           r"door|wall|me|ahead|front|away)\b|\bdistance to (it|that|this|the \w+)\b")


def converse_route(text, sess, extra=(), demo=False):
    """Conversation mode (owner 25 Nov): every sentence is for the model ('chat') except the live tools - what
    the camera sees, guidance, the weather - and 'stop'. No fixed answers, no safety-word intents."""
    sess.learn_name(text)
    i = R.classify(text, sess.last_intent, sess.since_intent(), extra)
    if demo and i not in LIVE_TOOLS and DEMO_DIST_RX.search((text or "").lower()):
        return "scene"                 # demo mode: "how far is it" -> the scene answer (distance only if read)
    return i if i in LIVE_TOOLS else "chat"


MORE_RX = _re.compile(r"\b(more|detail|details|detailed|longer|steps?|step by step|recipe|list|everything|"
                      r"explain|how (do|can|to)|tell me about|describe)\b")


def wants_more(question):
    """The user asked for more than a short answer ("explain", "step by step", "tell me more")."""
    return bool(MORE_RX.search((question or "").lower()))


def speakable(raw, long=False):
    """A model reply as something to SAY: list marks and symbols removed, only whole sentences, and at most three
    sentences (six when the user asked for more)."""
    t = _re.sub(r"[*_#`>|]+", " ", raw or "")
    t = _re.sub(r"(?m)^\s*(?:[-•]|\d+[.)])\s+(.*?)[.,;:]?\s*$", r"\1;", t)     # "- item" -> "item;"
    t = _re.sub(r"\s*\n+\s*", " ", t)
    t = _re.sub(r"\s+", " ", t).strip()
    t = _re.sub(r":\s+(?=[A-Z])", ": ", t)
    t = _re.sub(r";\s+(?=[A-Z][a-z]+ [a-z]+ [a-z]+ [a-z]+ )", ". ", t)       # a sentence after the list
    t = _re.sub(r";\s*$", ".", t).replace(";", ",")
    parts = _re.findall(r"[^.!?]+[.!?]+(?:[\"')\]]+)?|[^.!?]+$", t)
    parts = [p.strip() for p in parts if p.strip()]
    if len(parts) > 1 and not _re.search(r"[.!?][\"')\]]*$", parts[-1]):
        parts = parts[:-1]                                                  # cut off mid-sentence by the length limit
    out = " ".join(parts[:6 if long else 3]).strip()
    return out or (t[:200] if t else "")


def _words(s_):
    return "".join(c if c.isalnum() or c == " " else " " for c in (s_ or "").lower()).split()


def is_echo(heard, played):
    """The heard sentence is (mostly) what the loudspeaker just said: at least 60 % of its words are in it."""
    h, p_ = _words(heard), set(_words(played))
    if not h or not p_:
        return False
    return sum(w in p_ for w in h) / len(h) >= 0.6


def barge_in(heard, played, conf):
    """While something is being PLAYED only a command from the user counts: 'stop' / 'bye' / 'hey buddy', heard
    clearly, and only when the played sentence does not itself contain that word (then it is the loudspeaker).
    -> 'stop' | 'sleep' | 'wake' | None."""
    h, p_ = " ".join(_words(heard)), set(_words(played))
    if not h or conf < 0.6:
        return None
    if _re.fullmatch(r"(please )?(stop|quiet|be quiet|stop talking|enough)( buddy| please)?", h) \
            and not p_ & {"stop", "quiet", "enough"}:
        return "stop"
    if BYE_RX.search(h) and len(h.split()) <= 3 and not p_ & {"bye", "goodbye", "by", "buy", "night"}:
        return "sleep"
    if _re.fullmatch(r"(hey|hi|hello|okay) buddy", h) and "buddy" not in p_:
        return "wake"
    return None


def strip_echo(text, alert):
    """What the user said when a warning was playing at the same time: the warning's own words, heard through the
    loudspeaker, are taken out. -> the remaining text, or '' when (almost) nothing but the warning was heard."""
    norm = lambda s_: "".join(c if c.isalnum() or c == " " else " " for c in (s_ or "").lower()).split()   # noqa: E731
    h, a = norm(text), norm(alert)
    if not h or not a:
        return " ".join(h)
    keep = [True] * len(h)
    for i in range(len(h)):                          # contiguous runs of 2+ words that are in the warning
        for j in range(len(a)):
            k = 0
            while i + k < len(h) and j + k < len(a) and h[i + k] == a[j + k]:
                k += 1
            if k >= 2:
                for x in range(i, i + k):
                    keep[x] = False
    rest = [w for w, kp in zip(h, keep) if kp]
    near = set(a) | {"a", "the", "head", "had", "of", "is", "and", "obstacles", "pores", "paws", "pours", "polls"}
    novel = [w for w in rest if w not in near]
    if WAKE_RX.search(" ".join(rest)) or BYE_RX.search(" ".join(rest)):
        return " ".join(rest)
    return " ".join(rest) if len(novel) >= 3 else ""


MERGE_S = 4.5      # a sentence that comes this soon after the question before it is the same question going on


def keepable(played, prio):
    """While THIS is playing the user's words are kept (owner 26 Nov: the microphone must not be blank during
    alerts): a SafeStep warning (priority 2 or 3) or one of Buddy's own short fixed phrases. Buddy's answers are
    not in this list: what is heard while they play is still thrown away (it would be Buddy hearing himself)."""
    try:
        if int(prio) >= 2:
            return True
    except (TypeError, ValueError):
        pass
    p_ = (played or "").strip()
    return bool(p_) and any(p_.endswith(c) for c in CUES + [TOOL_CUE, WAKE_REPLY])


def converse_step(awake, text, conf=1.0, min_conf=0.5):
    """One recognised sentence -> (awake_after, action, question). Pure, so it can be tested without a microphone.
    action: 'ignore' | 'wake' | 'sleep' | 'ask'. Asleep, only the wake phrase does anything."""
    text = (text or "").strip().lower()
    if not text:
        return awake, "ignore", ""
    woke, rest = wake_split(text)
    if not awake:
        # asleep, only the full two-word phrase wakes ("everybody is here" was heard as "buddy" by the wake grammar)
        if woke and WAKE_RX.search(text).group(2) and conf >= min_conf:
            return True, ("ask" if len(rest.split()) >= 2 and not BYE_RX.search(rest) else "wake"), rest
        return False, "ignore", ""
    if BYE_RX.search(text):
        # 25 Nov 21:37: one word at confidence 0.15 (room noise) sent Buddy to sleep. A goodbye must be clear.
        return (False, "sleep", "") if conf >= 0.6 else (True, "ignore", "")
    if woke:
        return True, ("ask" if rest else "wake"), rest
    return True, "ask", text


def _llm(url, msgs, max_tokens, timeout):
    body = json.dumps({"messages": msgs, "max_tokens": max_tokens, "temperature": 0.5, "cache_prompt": True}).encode()
    req = urllib.request.Request(url + "/v1/chat/completions", data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())["choices"][0]["message"]["content"] or ""


def _llm_stream(url, msgs, max_tokens, timeout, on_text):
    """The reply as it is written. on_text(text so far) is called for every piece and returns True to stop
    (the connection is closed, which stops the model). -> (text, s to the first piece or None, total s)."""
    body = json.dumps({"messages": msgs, "max_tokens": max_tokens, "temperature": 0.5, "cache_prompt": True,
                       "stream": True}).encode()
    req = urllib.request.Request(url + "/v1/chat/completions", data=body, headers={"Content-Type": "application/json"})
    t0, ttft, full = time.monotonic(), None, ""
    with urllib.request.urlopen(req, timeout=timeout) as r:
        for line in r:
            line = line.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            dta = line[5:].strip()
            if dta == "[DONE]":
                break
            try:
                piece = (json.loads(dta)["choices"][0].get("delta") or {}).get("content") or ""
            except (ValueError, KeyError, IndexError):
                continue
            if not piece:
                continue
            if ttft is None:
                ttft = time.monotonic() - t0
            full += piece
            if on_text(full):
                break
    return full, ttft, time.monotonic() - t0


SENT_END = __import__("re").compile(r"[.!?][\"')\]]*\s+|\n+")
CUES = ["Let me think.", "One moment.", "Okay, let me see."]
TOOL_CUE = "Let me check."


def _norm(s):
    return " ".join("".join(c for c in s.lower() if c.isalnum() or c == " ").split())


REFUSAL_RX = __import__("re").compile(r"\b(can'?t|cannot|unable to) (assist|help) (you )?with (that|this)\b|"
                                      r"\bI can'?t do that\b|\bcan'?t continue this conversation\b|"
                                      r"\b(can'?t|cannot) (respond|reply|answer) (to )?(that|this)\b", 2)


def ask_model(url, sess, text, max_tokens=70, timeout=30.0, system=None):
    """Model reply with this conversation's context and the real date/time. If the small model just repeats one
    of its earlier answers (replay 2026-11-13: "A nice day is followed by another nice day" to four different
    questions), it is asked once more without the context. Returns (raw, seconds, retried)."""
    t0 = time.monotonic()
    system = system or safety.SYSTEM_PROMPT
    raw = _llm(url, sess.messages(system, text, extra_system=safety.clock_note()), max_tokens, timeout)
    retried = False
    repeated = sess.turns and _norm(raw) in {_norm(b) for _, b in sess.turns}
    # the small model refuses harmless small talk ("I love you" -> "I'm sorry, but I can't assist with that.");
    # only chat reaches the model, so a refusal is re-asked once as friendly small talk
    refused = REFUSAL_RX.search(raw or "")
    if repeated or refused:
        msgs = [{"role": "system", "content": system},
                {"role": "system", "content": safety.clock_note()}]
        if refused:
            msgs.append({"role": "system", "content": "This is friendly small talk. Reply warmly and briefly, "
                                                      "like a kind friend. Do not refuse."})
        msgs.append({"role": "user", "content": text[:500]})
        raw = _llm(url, msgs, max_tokens, timeout)
        retried = True
    return raw, time.monotonic() - t0, retried


def postprocess(raw, mode):
    """Model reply -> what is spoken. Optional output filter (strict/relaxed), then the walking-safety guard, which
    is ALWAYS applied (owner 2026-11-13: flexible chat, but walking-safety restrictions stay on in filter-off).
    Returns (spoken, info) where info says what was changed, for the log."""
    raw = (raw or "").strip() or "Sorry, I don't have an answer."
    info = []
    if mode in ("strict", "relaxed"):
        out, why = safety.check(raw, mode)
        if why and why != "empty":
            # the question was ordinary chat (surroundings/safety questions never reach the model), so a
            # blocked reply gets a plain apology instead of the safety explanation (owner: confusing)
            return "Sorry, I can't answer that one.", [f"{mode} filter {why}"]
        raw = out
    out, removed = safety.walking_guard(raw)
    if removed:
        info.append(f"walking guard removed {len(removed)} sentence(s)")
    return out, info


REDACT = [  # (pattern, replacement) for conversation words in buddy.log / demo.log
    (r"(-> intent \w+): .*$", r"\1: [deleted]"),
    (r"(; raw: ).*$", r"\1[deleted]"),
    (r"(SAY\[(chat|status)\] ).*$", r"\1[deleted]"),
    (r"(BUDDY -> speech queue \[[^\]]*\]: ).*$", r"\1[deleted]"),
]


def redact_logs(root):
    """Replace conversation words in every SafeStep buddy/demo log under `root`. Warnings and timings stay.
    The buddy's own open log is rewritten in place and its write position moved to the new end."""
    import glob
    import re
    rx = [(re.compile(p), r) for p, r in REDACT]
    n = 0
    own = None
    try:
        own = os.path.realpath(os.readlink("/proc/self/fd/1"))
    except OSError:
        pass
    files = (glob.glob(os.path.join(root, "**", "buddy*.log"), recursive=True)
             + glob.glob(os.path.join(root, "**", "demo*.log"), recursive=True))
    for f in files:
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                lines = fh.read().split("\n")
        except OSError:
            continue
        changed = 0
        for i, line in enumerate(lines):
            new = line
            for c, r in rx:
                new = c.sub(r, new)
            if new != line:
                lines[i], changed = new, changed + 1
        if not changed:
            continue
        data = "\n".join(lines)
        try:
            sys.stdout.flush()
            with open(f, "r+", encoding="utf-8") as fh:
                fh.write(data)
                fh.truncate()
            if own and os.path.realpath(f) == own:
                os.lseek(1, len(data.encode("utf-8")), os.SEEK_SET)
            n += changed
        except OSError:
            pass
    return n


class EchoMask:
    """v7.5 microphone feedback fix. The demo's Speaker writes the start/end of every utterance to a small file
    (/dev/shm/safestep_speaking.json). While SafeStep is speaking, and for `tail_s` after (Bluetooth playback
    lags the Jetson by a few hundred ms), microphone chunks are treated as SafeStep's own voice, not the user.
    The tail applies only to speech still playing when the mic opened or starting after it: the "Listening."
    cue already ends before the mic opens (owner-tuned timing), and masking its tail cut the first 0.3 s of the
    owner's words in all 19 saved recordings (echo_replay.py, 2026-11-13: "do you remember my name" ->
    "i'm under my name")."""

    def __init__(self, path, tail_s=0.6, t_open=None):
        self.path, self.tail_s, self.n_masked = path, tail_s, 0
        self.t_open = time.monotonic() if t_open is None else t_open
        self.seen_speaking = False

    def masked(self, now):
        if not self.path:
            return False
        try:
            with open(self.path) as f:
                s = json.load(f)
        except (OSError, ValueError):
            return False
        t = float(s.get("t_mono", -1e9))
        if s.get("speaking"):
            self.seen_speaking = True
            hit = True
        else:
            hit = (self.seen_speaking or t > self.t_open) and now - t < self.tail_s
        self.n_masked += hit
        return hit


class Endpointer:
    """When to stop recording (one call per 100 ms chunk). History on the owner's recordings, 2026-11-13:
    - v1 (floor from the first 0.3 s): when the user started at once the floor WAS their voice, speech was never
      detected and 11 of 20 recordings were cut at exactly 4.0 s (the end of longer questions was lost);
    - v2 (quietest-chunk floor, partial words): the cue's echo at mic-open counted as speech, then 0.8 s of quiet
      before the user began ended the recording after 0.9-1.5 s (nothing or a fragment heard).
    v3: ignore the first `guard` seconds (cue echo), never stop before `min_record`, after speech stop on `end_quiet`
    seconds of quiet, give up after `no_speech_s` without speech, hard cap `max_record`."""

    def __init__(self, a, guard=0.4, min_record=2.5, end_quiet=1.0):
        self.a, self.guard, self.min_record, self.end_quiet = a, guard, min_record, end_quiet
        self.floor, self.spoke, self.quiet_s = [], False, 0.0

    def update(self, rms, heard_words, el, step=0.1):
        if el < self.guard:
            return False
        self.floor.append(rms)
        self.peak = max(getattr(self, "peak", 0.0), rms)
        # relative to the loudest speech so far too: room noise (owner's room 130-525) must not count as speech
        th = min(max(3.0 * min(self.floor), self.a.min_rms, 0.1 * self.peak), self.a.max_threshold)
        if rms > th or heard_words:
            self.spoke, self.quiet_s = True, 0.0
        elif self.spoke:
            self.quiet_s += step
        if el >= self.a.max_record:
            return True
        if el < self.min_record:
            return False
        if self.spoke:
            return self.quiet_s >= self.end_quiet
        return el >= self.a.no_speech_s


class Buddy:
    def __init__(self, a):
        self.a = a
        os.makedirs(a.link_dir, mode=0o700, exist_ok=True)
        self.sock_path = os.path.join(a.link_dir, "buddy.sock")
        self.say_path = os.path.join(a.link_dir, "say.sock")
        if os.path.exists(self.sock_path):
            os.unlink(self.sock_path)
        self.rx = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.rx.bind(self.sock_path)
        os.chmod(self.sock_path, 0o600)
        self.rx.settimeout(0.5)
        self.tx = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.recording = threading.Event()
        self.stop_rec = threading.Event()
        self.busy = threading.Lock()                 # one conversation request at a time
        self.turn = 0                                # +1 on every push-to-talk: late replies to older turns are dropped
        self.conv = bool(getattr(a, "converse", False))          # v9.17 conversation mode
        self.system = safety.SYSTEM_PROMPT_CONVERSE if self.conv else safety.SYSTEM_PROMPT
        self.t_sorry = -1e9
        self.sess = Session(max_turns=11 if self.conv else 4)     # this conversation only, RAM only
        self.fast = self.conv and not getattr(a, "slow", False)  # v9.17 latency work; buddy_ctl slow|fast
        self.cur_tm, self.cue_i, self.fixed, self.prewarm_conn = None, 0, {}, None
        self.awake = bool(getattr(a, "start_awake", False))      # v9.17 --converse: asleep until "hey buddy"
        self.extra = tuple(x for x, on in (("weather", getattr(a, "converse", False)),
                                           ("find", getattr(a, "converse", False)),
                                           ("guide", getattr(a, "guide", False))) if on)
        self.last_city = None
        self.vosk_model, self.stt_why = self._load_vosk()
        self.llm_ok, self.llm_why = self._check_llm()
        self.lead_in = "" if self.conv else "Buddy,"             # in a conversation Buddy just answers
        self._load_tts()
        log(f"buddy ready | speech recognition: {'ON' if self.vosk_model else 'OFF (' + self.stt_why + ')'} | "
            f"conversation: {'ON' if self.llm_ok else 'OFF (' + self.llm_why + ')'} | "
            f"voice: {'Piper (natural)' if self.tts else 'standard espeak (' + self.tts_why + ')'}"
            + f" | conversation filter: {a.filter_mode.upper()}")

    # --- capabilities ------------------------------------------------------------------------------
    def _load_vosk(self):
        try:
            import vosk
        except ImportError:
            return None, "vosk not installed"
        if not os.path.isdir(self.a.vosk_model):
            return None, f"model folder missing: {self.a.vosk_model}"
        try:
            vosk.SetLogLevel(-1)
            return vosk.Model(self.a.vosk_model), ""
        except Exception as e:
            return None, f"model failed to load: {e.__class__.__name__}"

    def _check_llm(self):
        if not self.a.llm_url:
            return False, "disabled"
        try:
            with urllib.request.urlopen(self.a.llm_url + "/health", timeout=2) as r:
                body = r.read().decode("utf-8", "replace")
            return ('"ok"' in body or r.status == 200), ""
        except Exception as e:
            return False, f"local model server not reachable ({e.__class__.__name__})"

    # --- natural voice (Piper, offline) for buddy speech only -----------------------------------------
    def _load_tts(self):
        self.tts, self.tts_why, self.tts_cache, self.tts_n = None, "", {}, 0
        if not self.a.piper_voice or not os.path.isfile(self.a.piper_voice):
            self.tts_why = "voice file missing"
            return
        try:
            from piper import PiperVoice
            self.tts = PiperVoice.load(self.a.piper_voice)
            self.tts_dir = os.path.join(self.a.link_dir, "tts")
            os.makedirs(self.tts_dir, mode=0o700, exist_ok=True)
        except Exception as e:
            self.tts, self.tts_why = None, f"{e.__class__.__name__}: {e}"

    def render(self, text):
        """Piper -> WAV, loudness-matched to the espeak voice as sent to WILLEN (RMS ~1800 at 16-bit, peak <= 50 %),
        so the user's volume setting means the same loudness. Returns a path, or None (falls back to espeak)."""
        if self.tts is None:
            return None
        if text in self.tts_cache and os.path.isfile(self.tts_cache[text]):
            return self.tts_cache[text]
        try:
            import io
            import wave
            import numpy as np
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wf:
                self.tts.synthesize_wav(text, wf)
            buf.seek(0)
            with wave.open(buf) as wr:
                rate, a = wr.getframerate(), np.frombuffer(wr.readframes(wr.getnframes()), np.int16).astype(np.float32)
            rms = float(a.std()) or 1.0
            g = min(self.a.tts_rms / rms, 0.5 * 32767 / max(1.0, float(np.abs(a).max())))
            out = np.clip(a * g, -32767, 32767).astype(np.int16)
            self.tts_n += 1
            path = os.path.join(self.tts_dir, f"b{self.tts_n % 50:02d}.wav")
            with wave.open(path, "wb") as ww:
                ww.setnchannels(1); ww.setsampwidth(2); ww.setframerate(rate); ww.writeframes(out.tobytes())
            if len(text) < 40:
                cpath = os.path.join(self.tts_dir, f"c{len(self.tts_cache):02d}.wav")
                os.replace(path, cpath)
                self.tts_cache[text] = path = cpath
            return path
        except Exception as e:
            log(f"Piper render failed ({e.__class__.__name__}); using the standard voice")
            return None

    # --- output to the demo's Speaker ----------------------------------------------------------------
    def fixed_voice(self, text):
        """A short phrase rendered once into its own file, so it can be said at once (cues, 'Yes, I'm listening')."""
        if text in self.fixed and os.path.isfile(self.fixed[text]):
            return self.fixed[text]
        wav = self.render(text)
        if not wav:
            return None
        try:
            import hashlib
            import shutil
            path = os.path.join(self.tts_dir, "fixed_" + hashlib.md5(text.encode()).hexdigest()[:10] + ".wav")
            shutil.copyfile(wav, path)
            self.fixed[text] = path
            return path
        except OSError:
            return wav

    def _watch_audio(self, tm, kind, text, t_sent):
        """Timing: when does the loudspeaker actually start this sentence (the demo's 'now speaking' file)?"""
        end = time.monotonic() + 40.0
        while time.monotonic() < end:
            try:
                with open(self.a.speaking_file) as f:
                    sp = json.load(f)
            except (OSError, ValueError):
                sp = {}
            if sp.get("speaking") and str(sp.get("text") or "").endswith(text):
                t = time.monotonic()
                tm[kind + "_audio_ms"] = round((t - tm["t_end"]) * 1000)
                tm[kind + "_queue_ms"] = round((t - t_sent) * 1000)
                break
            time.sleep(0.03)
        if kind == "ans":
            tm["first_audio_ms"] = min(v for v in (tm.get("cue_audio_ms"), tm.get("ans_audio_ms"), 9e9) if v is not None)
            if tm["first_audio_ms"] >= 9e9:
                tm["first_audio_ms"] = None
            log("TIMING " + json.dumps({k: v for k, v in tm.items() if k != "t_end"}))

    def say(self, text, prio="chat", max_age=20.0, private=False):
        """private = conversation content: logged (here and by the demo) only as a word count unless --log-text."""
        if self.lead_in and not text.lower().startswith(self.lead_in.lower().rstrip(",")):
            text = f"{self.lead_in} {text}"
        t0 = time.monotonic()
        wav = self.fixed.get(text) if (text in self.fixed and os.path.isfile(self.fixed[text])) else self.render(text)
        tm = self.cur_tm
        if tm is not None and self.a.speaking_file and text != SORRY:
            kind = "cue" if text in CUES or text == TOOL_CUE else "ans"
            if kind + "_sent" not in tm:
                tm[kind + "_sent"] = True
                tm[kind + "_tts_ms"] = round((time.monotonic() - t0) * 1000)
                tm[kind + "_ready_ms"] = round((time.monotonic() - tm["t_end"]) * 1000)
                threading.Thread(target=self._watch_audio, args=(tm, kind, text, time.monotonic()),
                                 daemon=True).start()
        if wav:
            log(f"rendered with Piper in {time.monotonic() - t0:.2f} s")
        msg = {"text": text, "prio": prio, "max_age": max_age}
        if wav:
            msg["wav"] = wav
        hide = private and not self.a.log_text
        if hide:
            msg["private"] = True
        msg = json.dumps(msg).encode()
        try:
            self.tx.sendto(msg, self.say_path)
            log(f"SAY[{prio}] " + (f"({len(text.split())} words)" if hide else text))
        except OSError as e:
            log(f"cannot reach the demo's speech socket ({e.__class__.__name__}); not spoken")
        return wav

    @staticmethod
    def wav_seconds(path):
        try:
            import wave
            with wave.open(path) as w:
                return w.getnframes() / float(w.getframerate())
        except Exception:
            return None

    def warm_up(self):
        """Process the system prompt once at start-up so the first real answer is not slowed by it."""
        if not self.llm_ok:
            return
        try:
            body = json.dumps({"messages": [{"role": "system", "content": self.system},
                                            {"role": "user", "content": "Hello."}],
                               "max_tokens": 1, "cache_prompt": True}).encode()
            req = urllib.request.Request(self.a.llm_url + "/v1/chat/completions", data=body,
                                         headers={"Content-Type": "application/json"})
            t0 = time.monotonic()
            urllib.request.urlopen(req, timeout=60).read()
            log(f"model warmed up in {time.monotonic() - t0:.1f} s")
        except Exception as e:
            log(f"model warm-up failed ({e.__class__.__name__})")

    def stop_chat(self):
        try:
            self.tx.sendto(json.dumps({"cmd": "stop_chat"}).encode(), self.say_path)
        except OSError:
            pass

    # --- state ---------------------------------------------------------------------------------------
    def state(self):
        try:
            with open(self.a.state_file) as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def tof_summary(self):
        try:
            with open(self.a.tof_file) as f:
                s = json.load(f)
        except (OSError, ValueError):
            return None
        age = time.monotonic() - s.get("t_mono", -1e9)
        if not s.get("connected") or age > 2.0:
            return "Forward distance sensor: no data."
        return "Forward distance sensor connected; its readings are not used for warnings yet."

    # --- commands ------------------------------------------------------------------------------------
    def reply(self, intent, text, user_text="", prio="status", private=False, in_history=False, max_age=20.0):
        """Speak an answer and remember it as Buddy's last reply (for "repeat" and "say that simply")."""
        self.sess.note(intent, text, user_text, in_history)
        self.say(text, prio=prio, max_age=max_age, private=private)

    def handle_intent(self, intent, text=""):
        now = time.monotonic()
        st = self.state()
        dm = bool(getattr(self.a, "demo_mode", False))     # owner 26 Nov: plain answers, faults only in the log
        if intent == "stop":
            self.turn += 1                         # a model answer still being prepared is dropped too
            self.stop_chat()
            log("stopped by the user")
        elif intent == "repeat":                   # Buddy's last answer; the last warning if there is none
            if self.sess.last_reply:
                self.say(self.sess.last_reply, prio="status", private=True)
            else:
                self.reply("repeat_warning", R.repeat_warning(st, now))
        elif intent == "repeat_warning":
            self.reply(intent, R.repeat_warning(st, now))
        elif intent == "simpler":
            if self.sess.last_intent == "scene":   # re-read the CURRENT state, simply (never the model)
                self.reply("scene", R.scene_description(st, now, simple=True, demo=dm))
            elif self.sess.last_intent == "chat" and self.sess.turns:
                threading.Thread(target=self.converse, args=(SIMPLER_ASK,), daemon=True).start()
            elif self.sess.last_reply:
                self.say(self.sess.last_reply, prio="status", private=True)
            else:
                self.say("There's nothing to say more simply yet.", prio="status", max_age=5.0)
        elif intent == "name":
            self.reply(intent, self.sess.name_answer())
        elif intent == "forget":
            self.sess.forget()
            self.say("Okay, I've forgotten this conversation.", prio="status")
        elif intent == "delete_recordings":
            self.say(self.delete_recordings(), prio="status")
        elif intent == "status":
            self.llm_ok, self.llm_why = self._check_llm()
            rep = R.status_report(st, now, self.vosk_model is not None, self.llm_ok, self.tof_summary(), demo=dm)
            if dm:
                log("DEMO MODE status asked; full report (log only): " + R.status_report(
                    st, now, self.vosk_model is not None, self.llm_ok, self.tof_summary()))
            else:
                rep += f" Conversation filter: {self.a.filter_mode}."
            self.reply(intent, rep)
        elif intent == "scene":
            # not in the model context outside conversation mode (the model repeated old scene text, replay 01:36)
            self.reply(intent, R.scene_description(st, now, demo=dm), user_text=text, in_history=self.conv)
        elif intent == "safety":
            self.reply(intent, safety.REFUSAL + " You can ask me what the camera sees.")
        elif intent == "about":                    # v9.17: only outside conversation mode (there the model answers)
            self.reply(intent, R.ABOUT_TEXT[R.about_topic(text) or "buddy"])
        elif intent == "find":                     # v9.17: "do you see a chair?" from the camera state
            word, label = R.asked_object(text)
            self.reply(intent, R.find_answer(st, now, word, label, demo=dm), user_text=text, in_history=self.conv)
        elif intent == "guide":                    # v9.17: the demo's own side choice (only with --guide)
            self.reply(intent, R.guide_answer(st, now, demo=dm), user_text=text, in_history=self.conv)
        elif intent == "weather":                  # v9.17: free online service; says so when there is no internet
            threading.Thread(target=self.weather, args=(text,), daemon=True).start()
        elif intent == "unsure":
            self.say("Sorry, I didn't catch that. Please try again.", prio="status", max_age=5.0)
        elif intent == "chat":
            threading.Thread(target=self.converse, args=(text,), daemon=True).start()
        elif intent == "empty":
            self.say("I didn't hear anything.", prio="status", max_age=5.0)

    def cue(self, my_turn, text=None):
        """Something to say at once when the real answer needs longer (owner 25 Nov 22:00)."""
        if my_turn != self.turn:
            return
        if time.monotonic() - getattr(self, "t_voice", -1e9) < 0.7:
            return                                 # 26 Nov: the user is speaking again - no "One moment" over them
        if text is None:
            self.cue_i += 1
            text = CUES[self.cue_i % len(CUES)]
        self.say(text, prio="chat", max_age=6.0)

    def weather(self, text):
        import weather as W
        my_turn = self.turn
        t0 = time.monotonic()
        tmr = None
        if self.fast:
            tmr = threading.Timer(1.2, self.cue, args=(my_turn, TOOL_CUE))
            tmr.daemon = True
            tmr.start()
        out, city = W.answer(text, self.last_city)
        if tmr is not None:
            tmr.cancel()
        if self.cur_tm is not None:
            self.cur_tm["tool_ms"] = round((time.monotonic() - t0) * 1000)
        if city:
            self.last_city = city
        log(f"weather: answered in {time.monotonic() - t0:.1f} s"
            + (" (no internet)" if out == W.NO_NET else " (no city)" if out == W.NO_CITY else ""))
        if my_turn == self.turn:
            self.reply("weather", out, user_text=text, in_history=self.conv)
            if getattr(self, "fast", False):
                threading.Thread(target=self.prewarm, args=(my_turn,), daemon=True).start()

    # --- v9.17 conversation mode -------------------------------------------------------------------------
    def speaking_now(self, now):
        """SafeStep (a warning or Buddy himself) is playing, or stopped less than echo_tail ago: the webcam
        microphone hears the loudspeaker, so that audio must not be taken for the user."""
        if not self.a.speaking_file:
            return False
        try:
            with open(self.a.speaking_file) as f:
                sp = json.load(f)
        except (OSError, ValueError):
            return False
        return bool(sp.get("speaking")) or now - float(sp.get("t_mono", -1e9)) < self.a.echo_tail

    def speaking_state(self, now):
        """('buddy', '') while Buddy's own voice plays (the microphone must not hear Buddy as the user);
        ('alert', its text) while a SafeStep warning plays - the microphone stays OPEN then (owner 25 Nov) and
        the warning's words are removed from what was heard; (None, '') otherwise."""
        if not self.a.speaking_file:
            return None, ""
        try:
            with open(self.a.speaking_file) as f:
                sp = json.load(f)
        except (OSError, ValueError):
            return None, ""
        if not (bool(sp.get("speaking")) or now - float(sp.get("t_mono", -1e9)) < self.a.echo_tail):
            return None, ""
        # 25 Nov 21:45 (owner): nothing that is being played may be taken for the user - Buddy's voice, a status
        # line or a warning alike. ('alert' kept the microphone open for an hour; warning words leaked through.)
        self.play_prio = sp.get("prio")            # 26 Nov: warnings and cues no longer blank the microphone
        return "playing", str(sp.get("text") or "")

    def sorry(self, why=""):
        """Never silent (owner 25 Nov): say that the sentence was not understood (at most once in 4 s)."""
        # 25 Nov 22:09: on background noise this was said every 8 s. Now: at most once in 15 s, and after two in a
        # row Buddy waits quietly until a sentence is understood again.
        n = getattr(self, "sorry_n", 0)
        if time.monotonic() - self.t_sorry > 15.0 and n < 2:
            self.t_sorry, self.sorry_n = time.monotonic(), n + 1
            log("not understood" + (f" ({why})" if why else "") + ": saying sorry")
            self.say(SORRY, prio="status", max_age=8.0)
        else:
            log("not understood" + (f" ({why})" if why else "") + ": quiet (sorry was just said)")

    def on_sentence(self, text, conf, tm=None):
        was = self.awake
        self.awake, action, q = converse_step(self.awake, text, conf, self.a.wake_conf)
        if action == "ignore":
            return
        shown = f": {text!r}" if self.a.log_text else ""
        log(f"CONVERSE {'awake' if was else 'asleep'} -> {'awake' if self.awake else 'asleep'} ({action}, "
            f"{len(text.split())} words, confidence {conf:.2f}){shown}")
        if action == "sleep":
            self.turn += 1                         # an answer still being prepared is dropped
            self.stop_chat()
            self.say(BYE_REPLY, prio="status", max_age=6.0)
            return
        if action == "wake":
            self.turn += 1
            self.sess.touch()
            self.say(WAKE_REPLY, prio="status", max_age=4.0)
            return
        if self.sess.touch():
            log("conversation context expired after 10 minutes without talking")
        # 26 Nov (device run): "can you help me make a cup of ... tea" was answered after "of". A sentence that
        # follows the question before it within MERGE_S is the same question going on: the first answer is
        # dropped and the whole sentence is asked. (Needs the recogniser's timing, so only from the microphone.)
        prev = getattr(self, "last_ask", None)
        if tm is not None and prev is not None and prev[2] == self.turn \
                and time.monotonic() - prev[0] < MERGE_S:
            self.stop_chat()
            if self.sess.turns and self.sess.turns[-1][0] == prev[1]:
                self.sess.turns.pop()
            log(f"the user went on speaking: {len(q.split())} more words joined to the {len(prev[1].split())} "
                f"before (one question)")
            q = prev[1] + " " + q
        intent = converse_route(q, self.sess, self.extra, getattr(self.a, "demo_mode", False))
        words = len(q.split())
        if conf < getattr(self.a, "converse_conf", 0.45) or (intent == "chat" and words < 2 and conf < 0.8):
            if words >= 2:                         # one unclear word is noise, not a question
                self.sorry(f"{words} words, confidence {conf:.2f}")     # a prepared answer is NOT cancelled
            return
        self.turn += 1
        self.sorry_n = 0
        self.last_ask = (time.monotonic(), q, self.turn)
        tm = dict(tm or {})
        tm.setdefault("t_end", time.monotonic())
        tm.update(turn=self.turn, intent=intent, words=words, mode="fast" if self.fast else "slow",
                  context_turns=len(self.sess.turns))
        self.cur_tm = tm
        t_tool = time.monotonic()
        log(f"heard {len(q.split())} words (confidence {conf:.2f}) -> intent {intent}"
            + (f": {q!r}" if self.a.log_text else ""))
        self.handle_intent(intent, q)
        if intent in ("scene", "find", "guide"):
            tm["tool_ms"] = round((time.monotonic() - t_tool) * 1000)
            if getattr(self, "fast", False):
                threading.Thread(target=self.prewarm, args=(self.turn,), daemon=True).start()

    def converse_loop(self):
        """Continuous listening. One parec stream; while asleep a small wake-phrase grammar is used (much less
        likely to mistake other speech for the wake phrase), awake the full model. Restarts itself on any error."""
        import vosk
        for c_ in CUES + [TOOL_CUE, SORRY, WAKE_REPLY, BYE_REPLY]:
            self.fixed_voice(c_)                   # said at once, never waits for the voice to be rendered

        def _ready():
            for _ in range(90):                    # the model server needs up to a minute after a start
                ok_, _why = self._check_llm()
                if ok_:
                    self.llm_ok = True
                    t0_ = time.monotonic()
                    self.prewarm(self.turn)
                    log(f"model ready; conversation prompt prepared in {time.monotonic() - t0_:.1f} s")
                    return
                time.sleep(2.0)
        if getattr(self, "fast", False):
            threading.Thread(target=_ready, daemon=True).start()
        log("CONVERSE mode: the microphone is open all the time (owner's request); asleep until 'hey buddy'; "
            "words are " + ("LOGGED (--log-text)" if self.a.log_text else "not logged") + ", nothing is saved")
        while True:
            p = None
            try:
                cmd = ["parec", "--format=s16le", "--rate=16000", "--channels=1", "--latency-msec=50"]
                mic = pick_mic(self.a.mic)
                if mic:
                    cmd.append(f"--device={mic}")
                log("CONVERSE microphone: " + ("USB headset " if mic != self.a.mic else "webcam ") + str(mic)[:70])
                mic_checked = time.monotonic()
                p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                free = vosk.KaldiRecognizer(self.vosk_model, 16000)
                free.SetWords(True)
                try:
                    wake = vosk.KaldiRecognizer(self.vosk_model, 16000, json.dumps(WAKE_GRAMMAR))
                    wake.SetWords(True)
                except Exception as e:  # noqa: BLE001
                    wake = None
                    log(f"wake-phrase grammar not available ({e.__class__.__name__}); using the full model asleep")
                was_awake = self.awake
                alert_text, alert_t, alert_prio = "", -1e9, None
                t_stream0, nread, last_partial, t_partial = time.monotonic(), 0, "", time.monotonic()
                while True:
                    b = p.stdout.read(3200)
                    nread += len(b)
                    if not b:
                        raise OSError("microphone stream ended")
                    if time.monotonic() - mic_checked > 5.0:      # headset plugged in or pulled out?
                        mic_checked = time.monotonic()
                        if pick_mic(self.a.mic) != mic:
                            raise OSError("the microphone changed")
                    if self.recording.is_set():      # a push-to-talk recording owns the microphone words
                        continue
                    if self.awake != was_awake:      # state changed: start both recognisers clean
                        free.Reset()
                        if wake is not None:
                            wake.Reset()
                        was_awake = self.awake
                    if getattr(self, "mic_off", False):           # timing runs: typed questions only
                        continue
                    who, wtext = self.speaking_state(time.monotonic())
                    if who == "playing":             # heard now = the loudspeaker (or the user talking over it)
                        alert_text, alert_t = wtext or alert_text, time.monotonic()
                        alert_prio = getattr(self, "play_prio", None)
                    rec = wake if (not self.awake and wake is not None) else free
                    res, forced = None, False
                    if rec.AcceptWaveform(b):
                        res = json.loads(rec.Result())
                    elif rec is free:
                        # the words so far: when they stop changing, the user has stopped speaking. Fast mode
                        # ends the sentence after --end-silence instead of waiting for the recogniser's own rule.
                        pt = json.loads(rec.PartialResult()).get("partial", "")
                        if pt != last_partial:
                            last_partial, t_partial = pt, time.monotonic()
                            if pt and who != "playing":
                                self.t_voice = t_partial          # the user is speaking right now
                        elif pt and self.fast and who != "playing" \
                                and time.monotonic() - t_partial >= getattr(self.a, "end_silence", 1.1):
                            res, forced = json.loads(rec.FinalResult()), True
                    if res is not None:
                        now_ = time.monotonic()
                        tm = {"t_end": t_partial if last_partial else now_,
                              "eos_ms": round((now_ - t_partial) * 1000) if last_partial else None,
                              "stt_lag_ms": round((now_ - (t_stream0 + nread / 32000.0)) * 1000),
                              "eos_by": "end-silence rule" if forced else "recogniser"}
                        last_partial, t_partial = "", now_
                        text = " ".join(res.get("text", "").replace("[unk]", " ").split())
                        if self.awake:
                            text = R.clean_transcript(text) if not WAKE_RX.search(text) else text
                        if not text:
                            continue
                        ws = [w.get("conf", 0.0) for w in res.get("result", []) if w.get("word") != "[unk]"]
                        conf = sum(ws) / len(ws) if ws else 0.0
                        since = time.monotonic() - alert_t
                        if since < 0.9:              # something is (or just was) being played
                            cmd = barge_in(text, alert_text, conf)
                            if cmd is None:
                                # 26 Nov: a warning or a cue is playing -> the user's own words are kept
                                rest = strip_echo(text, alert_text) if keepable(alert_text, alert_prio) else ""
                                if not rest:
                                    log(f"ignored {len(text.split())} heard words: the loudspeaker was playing")
                                    continue
                                log(f"kept {len(rest.split())} of {len(text.split())} heard words: the user spoke "
                                    f"while a warning or a cue was playing")
                                text = rest
                            else:
                                log(f"the user interrupted the playback: {cmd}")
                                text = {"stop": "stop", "sleep": "bye", "wake": "hey buddy"}[cmd]
                        elif since < 3.0 and is_echo(text, alert_text):
                            log(f"ignored {len(text.split())} heard words: they match what was just played")
                            continue
                        elif since < 3.0 and keepable(alert_text, alert_prio):
                            text = strip_echo(text, alert_text) or text   # the warning's words out of the sentence
                        self.on_sentence(text, conf, tm)
            except Exception as e:  # noqa: BLE001
                log(f"CONVERSE listening stopped ({e.__class__.__name__}: {e}); restarting in 3 s")
                time.sleep(3)
            finally:
                if p is not None:
                    try:
                        p.terminate()
                    except OSError:
                        pass

    def delete_recordings(self):
        """Owner 2026-11-13: saved transcripts are optional and deletable. Removes the saved questions (WAV + JSON),
        Buddy's rendered speech files, this conversation's context, and the words in the buddy/demo logs."""
        n = 0
        d = self.a.utterance_dir
        if os.path.isdir(d):
            for f in os.listdir(d):
                if f.endswith((".wav", ".json")):
                    try:
                        os.remove(os.path.join(d, f))
                        n += f.endswith(".wav")
                    except OSError:
                        pass
        tdir = getattr(self, "tts_dir", None)
        if tdir and os.path.isdir(tdir):
            for f in os.listdir(tdir):
                try:
                    os.remove(os.path.join(tdir, f))
                except OSError:
                    pass
        self.tts_cache = {}
        self.sess.forget()
        nlines = redact_logs(self.a.log_root)
        log(f"deleted {n} saved recordings and redacted {nlines} log lines (owner request)")
        return (f"Deleted {n} saved recording{'s' if n != 1 else ''} and the conversation text in the logs."
                if n else "There were no saved recordings. I removed the conversation text from the logs.")

    def converse(self, text):
        if not self.llm_ok:
            self.llm_ok, self.llm_why = self._check_llm()
        if not self.llm_ok:
            self.say("My conversation part is still starting. Please ask me again in a moment." if self.conv else
                     "Conversation is not available yet. You can ask me to repeat the last warning, "
                     "give the status, or describe the scene.", prio="status")
            return
        if self.fast:
            return self.converse_fast(text)
        my_turn = self.turn
        if self.conv:                              # the newest question is answered; an older one gives way
            if not self.busy.acquire(timeout=25.0):
                self.sorry("still busy with the previous question")
                return
            if my_turn != self.turn:
                self.busy.release()
                return
        elif not self.busy.acquire(blocking=False):
            self.say("I'm still thinking about your last question.", prio="status", max_age=5.0)
            return
        try:
            long = self.conv and wants_more(text)
            raw, dt, retried = ask_model(self.a.llm_url, self.sess, text,
                                         (170 if long else 90) if self.conv else self.a.max_tokens,
                                         self.a.llm_timeout, self.system)
            if self.conv:
                raw = speakable(raw, long)
                while len(self.sess.turns) > 6:    # "slow" (before) mode: 6 turns, the oldest leaves every turn
                    self.sess.turns.popleft()
            if self.cur_tm is not None:
                self.cur_tm["llm_total_ms"] = round(dt * 1000)
            out, info = postprocess(raw, self.a.filter_mode)
            if retried:
                info.insert(0, "re-asked without context (it repeated an earlier answer)")
            _, would_strict = safety.check(raw, "strict")
            log(f"conversation: model {dt:.1f} s, context {len(self.sess.turns)} turn(s), filter "
                f"{self.a.filter_mode}; " + ("; ".join(info) if info else "spoken as answered")
                + f"; strict filter {'would have blocked' if would_strict else 'would have passed'}"
                + (f"; raw: {(raw or '')[:160]!r}" if self.a.log_text else ""))
            if self.reply_still_wanted(my_turn):
                self.reply("chat", out, user_text=text, prio="chat", private=True, in_history=True)
        except Exception as e:
            log(f"conversation failed: {e.__class__.__name__}: {e}")
            self.say(SORRY if self.conv else "Sorry, I couldn't answer that just now.", prio="status")
        finally:
            self.busy.release()

    def cancel_prewarm(self):
        c, self.prewarm_conn = self.prewarm_conn, None
        if c is not None:
            try:
                c.sock.shutdown(socket.SHUT_RDWR)
            except Exception:  # noqa: BLE001
                pass
            try:
                c.close()
            except Exception:  # noqa: BLE001
                pass

    def prewarm(self, my_turn):
        """After an answer: let the model read the conversation so far NOW (while Buddy speaks and the user
        thinks), so the next question only has to read the question. Cancelled when the next question arrives."""
        import http.client
        import urllib.parse
        try:
            u = urllib.parse.urlparse(self.a.llm_url)
            msgs = self.sess.messages(self.system, ".", extra_system=safety.clock_note())
            c = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=60)
            self.prewarm_conn = c
            t0 = time.monotonic()
            c.request("POST", "/v1/chat/completions",
                      body=json.dumps({"messages": msgs, "max_tokens": 1, "cache_prompt": True}),
                      headers={"Content-Type": "application/json"})
            c.getresponse().read()
            if my_turn == self.turn:
                log(f"conversation so far prepared for the next question in {time.monotonic() - t0:.1f} s")
        except Exception:  # noqa: BLE001      cancelled by the next question, or the server is busy: harmless
            pass
        finally:
            if self.prewarm_conn is not None and my_turn == self.turn:
                self.prewarm_conn = None

    def converse_fast(self, text):
        """v9.17 latency: the reply is streamed and each sentence is spoken as soon as it is complete."""
        my_turn, tm = self.turn, self.cur_tm if self.cur_tm is not None else {"t_end": time.monotonic()}
        if not self.busy.acquire(timeout=25.0):
            self.sorry("still busy with the previous question")
            return
        if my_turn != self.turn:
            self.busy.release()
            return
        long = wants_more(text)
        limit = 6 if long else 3
        spoken, st = [], {"done": 0, "removed": 0, "t_first": None}
        tmr = threading.Timer(1.2, self.cue, args=(my_turn,))
        tmr.daemon = True
        tmr.start()

        def speak(piece):
            s_ = speakable(piece, True)
            if not s_ or len(_words(s_)) < 2 and not spoken:
                return
            s_, removed = safety.walking_guard(s_)
            if removed:                            # a sentence about where to walk / what is clear: not spoken
                st["removed"] += 1
                return
            if not s_ or my_turn != self.turn:
                return
            tmr.cancel()
            if st["t_first"] is None:
                st["t_first"] = time.monotonic()
            spoken.append(s_)
            self.say(s_, prio="chat", max_age=45.0, private=True)

        def on_text(full):
            while len(spoken) < limit:
                m = SENT_END.search(full, st["done"])
                if not m and not spoken:
                    pend = full[st["done"]:]
                    k = pend.find(", ", 30)
                    if k > 0 and len(_words(pend[:k])) >= 6 and len(_words(pend)) >= len(_words(pend[:k])) + 2:
                        m = __import__("re").compile(r", ").search(full, st["done"] + k)
                if not m:
                    break
                piece, st["done"] = full[st["done"]:m.end()], m.end()
                if len(_words(piece)) >= 2:
                    speak(piece)
            return len(spoken) >= limit or my_turn != self.turn

        t_req = time.monotonic()
        try:
            msgs = self.sess.messages(self.system, text, extra_system=safety.clock_note())
            full, ttft, total = _llm_stream(self.a.llm_url, msgs, 170 if long else 90, self.a.llm_timeout, on_text)
            tail = full[st["done"]:].strip()
            if tail and len(spoken) < limit and my_turn == self.turn and (not spoken or tail[-1:] in ".!?\"')"):
                speak(tail)                        # the last sentence (the stream ended without a space after it)
            tmr.cancel()
            tm.update(llm_wait_ms=round((t_req - tm["t_end"]) * 1000),
                      llm_first_token_ms=None if ttft is None else round(ttft * 1000),
                      llm_first_sentence_ms=None if st["t_first"] is None else round((st["t_first"] - t_req) * 1000),
                      llm_total_ms=round(total * 1000), sentences=len(spoken))
            log(f"conversation: streamed, first words after {ttft if ttft is not None else -1:.1f} s, "
                f"{len(spoken)} sentence(s) in {total:.1f} s, context {len(self.sess.turns)} turn(s)"
                + (f"; walking guard removed {st['removed']}" if st["removed"] else "")
                + (f"; raw: {full[:160]!r}" if self.a.log_text else ""))
            log("TIMING_LLM " + json.dumps({k: tm.get(k) for k in ("turn", "llm_wait_ms", "llm_first_token_ms",
                                                                    "llm_first_sentence_ms", "llm_total_ms",
                                                                    "sentences")}))
            if my_turn == self.turn:
                if spoken:
                    self.sess.note("chat", " ".join(spoken), text, True)
                    if len(self.sess.turns) >= 10:             # trim in a block: the prefix stays reusable
                        for _ in range(len(self.sess.turns) - 6):
                            self.sess.turns.popleft()
                elif st["removed"]:
                    self.reply("chat", safety.WALKING_GUARD_MSG, user_text=text, in_history=True)
                else:
                    self.say(SORRY, prio="status", max_age=8.0)
        except Exception as e:  # noqa: BLE001
            tmr.cancel()
            log(f"conversation failed: {e.__class__.__name__}: {e}")
            if my_turn == self.turn and not spoken:
                self.say(SORRY, prio="status", max_age=8.0)
        finally:
            self.busy.release()
        if my_turn == self.turn:
            threading.Thread(target=self.prewarm, args=(my_turn,), daemon=True).start()

    # --- push-to-talk ------------------------------------------------------------------------------------
    def reply_still_wanted(self, my_turn):
        """A model reply that arrives after the user pressed t again (or while the mic is open) is dropped, so it
        can never play into the microphone (2026-11-13 01:11: Buddy's late reply was recorded as the question)."""
        if my_turn != self.turn or self.recording.is_set():
            log("late reply dropped: the user started a new question")
            return False
        return True

    def ptt(self):
        if getattr(self.a, "converse", False) and self.vosk_model is not None:
            self.awake = True                      # v9.17: in conversation mode the key simply wakes Buddy
            self.turn += 1
            self.sess.touch()
            self.say(WAKE_REPLY, prio="status", max_age=4.0)
            return
        if self.recording.is_set():               # second press = stop listening now
            self.stop_rec.set()
            return
        self.turn += 1
        if self.vosk_model is None:
            self.say("Voice commands are not installed. Use the keys: r to repeat, i for status, "
                     "d to describe.", prio="status")
            return
        threading.Thread(target=self.listen, daemon=True).start()

    def save_utterance(self, pcm, raw_text, conf, intent, keep=20):
        """Owner consent 2026-11-13: keep the last `keep` spoken questions LOCALLY (16 kHz mono WAV + JSON) for
        comparing recognition models offline. Never uploaded."""
        try:
            import wave
            d = self.a.utterance_dir
            os.makedirs(d, mode=0o700, exist_ok=True)
            stem = os.path.join(d, time.strftime("%Y%m%d-%H%M%S"))
            with wave.open(stem + ".wav", "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(pcm)
            with open(stem + ".json", "w") as f:
                json.dump({"heard": raw_text, "confidence": round(conf, 3), "intent": intent,
                           "model": os.path.basename(self.a.vosk_model), "seconds": round(len(pcm) / 32000, 2)}, f)
            wavs = sorted(x for x in os.listdir(d) if x.endswith(".wav"))
            for old in wavs[:-keep]:
                for ext in (".wav", ".json"):
                    try:
                        os.remove(os.path.join(d, old[:-4] + ext))
                    except OSError:
                        pass
            log(f"saved utterance {os.path.basename(stem)}.wav ({len(pcm) / 32000:.1f} s)")
        except Exception as e:
            log(f"could not save utterance ({e.__class__.__name__})")

    def listen(self):
        import vosk
        self.recording.set()
        self.stop_rec.clear()
        try:
            cue = self.say("Listening.", prio="status", max_age=3.0)
            dur = self.wav_seconds(cue) if cue else None
            # open the microphone as the cue ENDS: known cue length + playback/Bluetooth start (~0.35 s);
            # a fixed 2.4 s opened it ~1 s late and lost "What day" on 2026-11-12 23:53
            wait = dur + self.a.cue_tail if dur else self.a.cue_wait
            log(f"cue {dur:.2f} s -> microphone opens after {wait:.2f} s" if dur else f"microphone opens after {wait:.2f} s")
            time.sleep(wait)
            rec = vosk.KaldiRecognizer(self.vosk_model, 16000)
            rec.SetWords(True)                     # per-word confidence
            cmd = ["parec", "--format=s16le", "--rate=16000", "--channels=1", "--latency-msec=50"]
            if self.a.mic:
                cmd.append(f"--device={self.a.mic}")
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            import numpy as np
            chunk, t0, n_words = 3200, time.monotonic(), 0
            ep = Endpointer(self.a)
            echo = EchoMask(self.a.speaking_file, self.a.echo_tail)
            audio = []
            while not self.stop_rec.is_set():
                b = p.stdout.read(chunk)
                if not b:
                    break
                el = time.monotonic() - t0
                if echo.masked(time.monotonic()):
                    # v7.5: SafeStep (a warning, or Buddy's own voice) is playing: the webcam mic hears the
                    # speaker, so these 100 ms are replaced by silence and do not count for end-of-speech
                    b = bytes(len(b))
                    audio.append(b)
                    rec.AcceptWaveform(b)
                    if el >= self.a.max_record:
                        break
                    continue
                audio.append(b)
                rec.AcceptWaveform(b)
                rms = float(np.sqrt(np.mean(np.frombuffer(b, np.int16).astype(np.float32) ** 2)))
                # NEW words only: Vosk's partial text keeps growing for the whole utterance, so "non-empty" stayed
                # true after the first word and every recording ran to the 8 s cap (2026-11-13 01:09-01:13)
                partial = json.loads(rec.PartialResult()).get("partial", "").strip()
                new_words = len(partial.split()) > n_words
                n_words = max(n_words, len(partial.split()))
                if ep.update(rms, new_words, el):
                    break
            p.terminate()
            if echo.n_masked:
                log(f"microphone: ignored {echo.n_masked * 0.1:.1f} s while SafeStep was speaking")
            res = json.loads(rec.FinalResult())
            text = R.clean_transcript(res.get("text", "").strip())
            confs = [w.get("conf", 0.0) for w in res.get("result", []) if w.get("word", "").lower() in text.split()]
            conf = sum(confs) / len(confs) if confs else 0.0
            if self.sess.touch():
                log("conversation context expired after 10 minutes without talking")
            intent = route(text, self.sess, self.extra)
            if intent == "chat" and (len(text.split()) < 3 or conf < self.a.min_conf):
                intent = "unsure"                  # never send a doubtful transcript to the model (23:57 'or concerned')
            log(f"heard {len(text.split())} words (confidence {conf:.2f}) -> intent {intent}"
                + (f": {text!r}" if self.a.log_text else ""))
            if self.a.save_utterances:
                self.save_utterance(b"".join(audio), res.get("text", ""), conf, intent)
            self.handle_intent(intent, text)
        except Exception as e:
            log(f"listening failed: {e.__class__.__name__}: {e}")
            self.say("Sorry, the microphone did not work.", prio="status")
        finally:
            self.recording.clear()

    # --- main loop ---------------------------------------------------------------------------------------
    def run(self):
        while True:
            try:
                data = self.rx.recv(2048)
            except socket.timeout:
                continue
            try:
                ev = json.loads(data.decode("utf-8", "replace"))
            except ValueError:
                continue
            if ev.get("event") == "ptt":
                self.ptt()
            elif ev.get("event") == "cmd":
                name = ev.get("name")
                if name == "repeat":                              # key r: the last WARNING, as before
                    self.handle_intent("repeat_warning")
                elif name in ("repeat_reply", "status", "scene", "stop", "simpler", "forget"):
                    self.handle_intent("repeat" if name == "repeat_reply" else name)
                elif name == "delete-recordings":
                    self.handle_intent("delete_recordings")
                elif name == "chat" and ev.get("text"):           # typed text: same routing as speech
                    self.sess.touch()
                    self.handle_intent(route(ev["text"], self.sess, self.extra), ev["text"])
                elif name == "ask" and ev.get("text"):            # v9.17 timing runs: a question as if heard
                    self.awake = True
                    self.on_sentence(str(ev["text"]).lower()[:300], 1.0,
                                     {"t_end": time.monotonic(), "eos_ms": None, "stt_lag_ms": None,
                                      "eos_by": "typed"})
                elif name in ("micoff", "micon"):
                    self.mic_off = name == "micoff"
                    log("microphone " + ("ignored (timing run)" if self.mic_off else "listening again"))
                elif name in ("fast", "slow"):
                    self.fast = self.conv and name == "fast"
                    self.cancel_prewarm()
                    self.sess.forget()
                    log(f"latency mode: {name} (conversation forgotten so both modes start equal)")
                elif name in ("wake", "sleep"):                   # v9.17: buddy_ctl.py wake|sleep
                    self.on_sentence("hey buddy" if name == "wake" else "bye", 1.0)
                elif name == "say" and ev.get("text"):            # fixed phrase in the buddy voice (sound checks)
                    self.say(str(ev["text"])[:200], prio="status", max_age=10.0)


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser()
    ap.add_argument("--link-dir", default=LINK_DIR)
    ap.add_argument("--state-file", default="/dev/shm/safestep_state.json")
    ap.add_argument("--tof-file", default="/dev/shm/safestep_tof.json")
    # Indian-English small model: on the owner's 20 saved recordings it got "tell me a joke", "describe what you see",
    # "what do you see" right where the US model failed, and was ~40 % faster (tests/compare_vosk.py, 2026-11-13).
    ap.add_argument("--vosk-model", default=os.path.join(here, "models", "vosk-model-small-en-in-0.4"))
    ap.add_argument("--mic", default="alsa_input.usb-Sonix_Technology_Co.__Ltd._Lenovo_FHD_Webcam_Audio_SN0001-02"
                                     ".analog-stereo", help="PulseAudio source name ('' = default source)")
    ap.add_argument("--llm-url", default="http://127.0.0.1:8081", help="local llama.cpp server ('' = off)")
    ap.add_argument("--llm-timeout", type=float, default=30.0)
    ap.add_argument("--max-tokens", type=int, default=70)
    ap.add_argument("--max-record", type=float, default=8.0)
    ap.add_argument("--no-speech-s", type=float, default=5.0)
    ap.add_argument("--max-threshold", type=float, default=1500.0,
                    help="speech threshold cap (16-bit RMS); the owner's speech measured 3700-7000 RMS")
    ap.add_argument("--min-rms", type=float, default=300.0)
    # Owner decision 2026-11-13 00:14: filter OFF is the project default (tried relaxed; owner chose off).
    # In every mode surroundings/safety/direction questions get the fixed answers, the status report names the
    # mode, and every model reply is logged with what the strict filter would have done.
    ap.add_argument("--filter-mode", choices=("off", "relaxed", "strict"), default="off",
                    help="conversation output filter: off = raw replies; relaxed = only world claims "
                         "(distance, clear/safe, directions, seeing, position, navigation); strict = previous list")
    ap.add_argument("--save-utterances", action="store_true",
                    help="keep the last 20 spoken questions locally (owner consent) for offline model comparison")
    ap.add_argument("--utterance-dir", default=os.path.join(here, "utterances"))
    ap.add_argument("--log-root", default=os.path.expanduser("~/safestep/logs"),
                    help="logs searched by 'delete my recordings' (conversation words are redacted there)")
    ap.add_argument("--min-conf", type=float, default=0.70,
                    help="mean Vosk word confidence needed before a chat question goes to the model")
    ap.add_argument("--cue-tail", type=float, default=0.35,
                    help="s added to the cue's own length before the mic opens (playback + Bluetooth start)")
    ap.add_argument("--speaking-file", default="/dev/shm/safestep_speaking.json",
                    help="v7.5: the demo's 'now speaking' file; mic audio is ignored while SafeStep speaks ('' = off)")
    ap.add_argument("--echo-tail", type=float, default=0.6,
                    help="v7.5: s after SafeStep stops speaking that the mic still ignores (Bluetooth delay)")
    ap.add_argument("--cue-wait", type=float, default=2.4,
                    help="s between sending 'Listening.' and opening the mic (0.9 s let the Bluetooth-delayed cue "
                         "into the recording on 2026-11-12)")
    ap.add_argument("--log-text", action="store_true", help="also log recognised words (off: privacy)")
    ap.add_argument("--piper-voice", default=os.path.join(here, "voices", "en_US-lessac-medium.onnx"),
                    help="Piper voice for buddy speech ('' = standard espeak voice)")
    ap.add_argument("--tts-rms", type=float, default=1800.0,
                    help="loudness target (16-bit RMS) = espeak voice level measured on the WILLEN output")
    ap.add_argument("--converse", action="store_true",
                    help="v9.17: listen continuously; 'hey buddy' wakes Buddy, 'bye' sends him to sleep. OFF by "
                         "default (push-to-talk only)")
    ap.add_argument("--start-awake", action="store_true", help="v9.17: with --converse, start awake")
    ap.add_argument("--wake-conf", type=float, default=0.5, help="v9.17: confidence needed for the wake phrase")
    ap.add_argument("--end-silence", type=float, default=1.1,
                    help="v9.17: s without a new word after which a sentence is taken as finished (fast mode)")
    ap.add_argument("--slow", action="store_true", help="v9.17: conversation mode without the latency changes")
    ap.add_argument("--converse-conf", type=float, default=0.45,
                    help="v9.17: below this mean word confidence Buddy says he did not catch the sentence")
    ap.add_argument("--guide", action="store_true",
                    help="v9.17: answer 'can you guide me' from the demo's side choice (the demo needs --guide too)")
    ap.add_argument("--demo-mode", action="store_true",
                    help="owner 26 Nov: scene / find / guide answers in plain words, no fault or limit sentences; "
                         "a distance only when the demo publishes a reading (OFF by default)")
    a = ap.parse_args()
    b = Buddy(a)
    threading.Thread(target=b.warm_up, daemon=True).start()
    if a.converse and b.vosk_model is not None:
        threading.Thread(target=b.converse_loop, daemon=True).start()
    elif a.converse:
        log("CONVERSE mode not started: speech recognition is OFF (" + b.stt_why + ")")
    b.run()


if __name__ == "__main__":
    main()
