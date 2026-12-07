"""SafeStep v7.4 DEV: link between the obstacle demo (detect_demo.py) and the buddy process (buddy/buddy.py).

Design rule: the obstacle pipeline never waits for the buddy.
- The demo PUBLISHES a small state file (atomic replace, about every 0.5 s) that the buddy may read.
- The demo RECEIVES speech requests from the buddy on a non-blocking UNIX datagram socket and puts them
  into the same Speaker queue as everything else, at PRIO_CHAT (conversation) or PRIO_STATUS (command
  replies). Warnings (PRIO_WARNING) and urgent messages (PRIO_URGENT) therefore interrupt the buddy at
  once, and buddy speech waits behind them.
- The demo SENDS key events (push-to-talk and the command keys) to the buddy's socket. If the buddy is
  not running, the send fails silently after one log line; obstacle processing is unaffected.
No distances and no "clear"/"safe" statements are produced here: the state contains only what the
demo already shows (labels, rough image position, warning texts, health).
"""
import json
import os
import socket
import time

LINK_DIR = "/tmp/safestep"
SAY_SOCK = "say.sock"          # demo listens (buddy -> demo speech requests)
BUDDY_SOCK = "buddy.sock"      # buddy listens (demo -> buddy key events)
STATE_FILE = "/dev/shm/safestep_state.json"
MAX_MSG = 2048


def position_word(box, frame_w):
    cx = (box[0] + box[2]) / 2 / frame_w
    return "left" if cx < 1 / 3 else ("right" if cx > 2 / 3 else "ahead")


class BuddyLink:
    def __init__(self, link_dir=LINK_DIR, state_file=STATE_FILE, log=print, lead_in="Buddy,"):
        self.dir, self.state_file, self.log = link_dir, state_file, log
        self.lead_in = (lead_in or "").strip()
        os.makedirs(link_dir, mode=0o700, exist_ok=True)
        self.say_path = os.path.join(link_dir, SAY_SOCK)
        self.buddy_path = os.path.join(link_dir, BUDDY_SOCK)
        if os.path.exists(self.say_path):
            os.unlink(self.say_path)
        self.rx = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.rx.bind(self.say_path)
        os.chmod(self.say_path, 0o600)
        self.rx.setblocking(False)
        self.tx = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.tx.setblocking(False)
        self.last_pub = 0.0
        self.buddy_ok = None
        self.received = 0

    # --- buddy -> demo ---------------------------------------------------------------------------
    def poll(self, speaker, prio_chat, prio_status, max_per_call=4):
        """Non-blocking: hand any waiting buddy speech requests to the Speaker. Returns handled count."""
        n = 0
        while n < max_per_call:
            try:
                data = self.rx.recv(MAX_MSG)
            except (BlockingIOError, InterruptedError):
                break
            except OSError:
                break
            n += 1
            try:
                msg = json.loads(data.decode("utf-8", "replace"))
            except ValueError:
                continue
            if msg.get("cmd") == "stop_chat":
                speaker.stop_chat()
                continue
            text = str(msg.get("text", "")).strip()[:400]
            if not text:
                continue
            prio = prio_status if msg.get("prio") == "status" else prio_chat
            if self.lead_in and not text.lower().startswith(self.lead_in.lower().rstrip(",")):
                # WILLEN loses the start of each phrase after idle even when the Jetson sends silence first
                # (2026-11-12 check: words began +0.52 s after 0.5 s of silence, start still clipped), so the
                # loss must fall on an audible word. "Buddy," also tells the listener it is not a warning.
                text = f"{self.lead_in} {text}"
            # v7.4c: conversation text is private (owner: transcripts optional) - logged only as a word count
            shown = f"({len(text.split())} words)" if msg.get("private") else text[:80]
            self.log(f"BUDDY -> speech queue [{'status' if prio == prio_status else 'chat'}"
                     f"{', voice muted' if speaker.muted else ''}]: {shown}")
            wav = msg.get("wav")
            if wav and not (isinstance(wav, str) and wav.startswith(os.path.join(self.dir, "tts") + os.sep)
                            and wav.endswith(".wav") and os.path.isfile(wav)):
                wav = None                        # only pre-rendered buddy audio from our own folder is played
            speaker.say(text, priority=prio, max_age=float(msg.get("max_age", 20.0)), audio_file=wav)
            self.received += 1
        return n

    # --- demo -> buddy ---------------------------------------------------------------------------
    def send_event(self, event, **kw):
        msg = dict(kw, event=event, t=time.monotonic())
        try:
            self.tx.sendto(json.dumps(msg).encode(), self.buddy_path)
            if self.buddy_ok is not True:
                self.log(f"buddy link: event '{event}' delivered")
            self.buddy_ok = True
            return True
        except OSError as e:
            if self.buddy_ok is not False:
                self.log(f"buddy link: buddy not running ({e.__class__.__name__}); event '{event}' not delivered")
            self.buddy_ok = False
            return False

    # --- state for the buddy ---------------------------------------------------------------------
    def publish(self, now, state, every_s=0.5):
        if now - self.last_pub < every_s:
            return False
        self.last_pub = now
        tmp = self.state_file + ".tmp"
        with open(tmp, "w") as f:
            json.dump(state, f)
        os.replace(tmp, self.state_file)
        return True

    def close(self):
        for s in (self.rx, self.tx):
            try:
                s.close()
            except OSError:
                pass
        try:
            os.unlink(self.say_path)
        except OSError:
            pass


def build_state(now, version, fps, speaker, flt, labels, spoken_text_fn, frame_w, camera_problems, degraded,
                sensor_snap, prio_warning):
    """Only facts the demo already has. Object entries: spoken-style name (generic when the label is not
    trusted, same naming rule as warnings), rough image position, whether it is in the walking corridor."""
    objects = []
    for t in flt.tracker.tracks:
        if t.missed:
            continue
        inside = flt.status.get(t.id, (False, ""))[0]
        try:
            text, _ = spoken_text_fn(t)
        except Exception:
            text = ""
        name = text.split(":", 1)[1].strip() if text.lower().startswith("possible obstacle:") else None
        objects.append({"name": name, "label_raw": labels[t.cls], "pos": position_word(t.box, frame_w),
                        "in_path": bool(inside), "alerted": bool(t.alerted)})
    lw = speaker.last_warning
    sensors = None
    if sensor_snap is not None:
        sensors = {"link": sensor_snap["link"],
                   "zones": {str(k): {"label": v["label"], "state": v["state"],
                                      "mm": v["mm"] if v["state"] == "ok" else None}
                             for k, v in sensor_snap["sensors"].items()}}
    return {
        "t_mono": now, "wall": time.strftime("%H:%M:%S"), "version": version, "fps": round(fps, 1),
        "voice": "off" if not speaker.enabled else ("muted" if speaker.muted else "on"),
        "last_warning": {"text": lw[0], "age_s": round(now - lw[1], 1)} if lw else None,
        "objects": objects, "camera_problems": sorted(camera_problems), "degraded": list(degraded),
        "sensors": sensors,
    }
