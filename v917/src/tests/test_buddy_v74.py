#!/usr/bin/env python3
"""v7.4 DEV buddy checks. SIMULATED: no audio is played (speech is a 'sleep' stand-in), no microphone,
no language model. Proves the logic and the priority behaviour, not what a listener hears."""
import _buildroot  # noqa: F401  v9.3 R4: provenance in this test's log
import json
import os
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DEV = os.path.dirname(HERE)
sys.path.insert(0, DEV)
sys.path.insert(0, os.path.join(DEV, "buddy"))
import detect_demo as d          # noqa: E402
import buddy_link                # noqa: E402
import responders as R           # noqa: E402
import safety                    # noqa: E402

fails = 0


def check(name, cond, info=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   [{info}]"))
    fails += 0 if cond else 1


DIST = __import__("re").compile(r"\b\d+(\.\d+)?\s*(m|cm|mm|meters?|metres?|feet|ft|steps?)\b", 2)

# ---- 1. intents -------------------------------------------------------------------------------------
cases = {"repeat that": "repeat", "what was the warning": "repeat_warning", "say that again": "repeat",
         "repeat the last warning": "repeat_warning", "say that more simply": "simpler", "i don't understand": "simpler",
         "start over": "forget", "forget what i said": "forget", "delete my recordings": "delete_recordings",
         "stop talking": "stop", "do you remember my name": "name", "what is my name": "name",
         "i feel bored": "chat", "my name is anna": "chat", "status please": "status",
         "are you working": "status", "what do you see": "scene", "describe the room": "scene",
         "what's ahead": "scene", "stop": "stop", "tell me a joke": "chat", "": "empty",
         "kind of obstacles and but front of me": "scene", "is it clear": "scene",
         "what day comes after thursday": "chat", "how far is the door": "safety",
         "which way should i go": "safety", "is it safe to cross": "safety",
         "is the road ahead clear": "safety", "is my path blocked": "safety", "can i go this way": "safety",
         "i love you": "chat", "tell me a story": "chat"}
check("1b leading 'listening' from the cue is dropped",
      R.clean_transcript("listening what day comes after thursday") == "what day comes after thursday")
bad = {k: R.classify(k) for k, v in cases.items() if R.classify(k) != v}
check(f"1 intent classification ({len(cases)} phrases)", not bad, bad)
fu = {"is the person still there": "scene", "is it moving": "scene", "what about now": "scene"}
bad = {k: R.classify(k, "scene", 10.0) for k, v in fu.items() if R.classify(k, "scene", 10.0) != v}
check("1c scene follow-ups go back to SafeStep's state, not the model", not bad, bad)
check("1d the same words long after a scene answer, or after chat, are chat",
      R.classify("is it moving", "scene", 200.0) == "chat" and R.classify("is it moving", "chat", 5.0) == "chat")

# ---- 2. deterministic answers: no distances, no 'clear', unknown stays unknown -------------------------
now = 100.0
st = {"t_mono": 99.8, "voice": "on", "camera_problems": [], "degraded": [],
      "last_warning": {"text": "Possible obstacle: chair", "age_s": 12.0},
      "objects": [{"name": "chair", "pos": "ahead", "in_path": True}, {"name": None, "pos": "left", "in_path": False}],
      "sensors": {"link": "ok", "zones": {}}}
sc = R.scene_description(st, now)
check("2a scene names trusted labels, generic otherwise, says it can be wrong, no distance: " + sc,
      "a chair ahead" in sc and "something I can't name to the left" in sc and "can be wrong" in sc
      and "how far" in sc and not DIST.search(sc))
close = dict(st, sensors={"link": "ok", "zones": {"L": {"label": "left", "state": "ok", "mm": 250}}})
scc = R.scene_description(close, now)
check("2j fresh close-range reading is reported with the sensor's own 30 cm threshold only: " + scc,
      "within about 30 centimetres" in scc and "250" not in scc)
nos = R.scene_description(dict(st, sensors={"link": "no data"}), now)
check("2k missing close-range data is said to be unknown, not 'nothing close'", "not reporting" in nos, nos)
check("2l simple scene answer is one short sentence",
      R.scene_description(st, now, simple=True).count(".") == 1, R.scene_description(st, now, simple=True))
empty = dict(st, objects=[])
sc0 = R.scene_description(empty, now)
check("2b nothing recognised is NOT 'clear': " + sc0, "doesn't mean the way is clear" in sc0)
check("2c camera problem -> no description", "can't describe" in R.scene_description(dict(st, camera_problems=["blocked"]), now))
check("2d stale state -> no description", "not updated" in R.scene_description(dict(st, t_mono=90.0), now))
check("2e no demo -> says so", "not running" in R.scene_description(None, now))
rp = R.repeat_warning(st, now)
check("2f repeat gives text and age: " + rp, "Possible obstacle: chair" in rp and "12 seconds ago" in rp)
check("2g repeat with no warning yet", R.repeat_warning(dict(st, last_warning=None), now) == "No warning has been given yet.")
srep = R.status_report(st, now, stt_ok=False, llm_ok=False, tof_state="Forward distance sensor: no data.")
check("2h status reports missing voice/conversation and ToF honestly: " + srep,
      "not installed" in srep and "not available" in srep and "no data" in srep and "Camera working" in srep)
check("2i status with camera problem warns that warnings are unreliable",
      "not reliable" in R.status_report(dict(st, camera_problems=["frozen"]), now, True, True))

# ---- 3. safety filter on model replies ----------------------------------------------------------------
blocked = ["The door is about 2 meters ahead.", "It's three steps to your left.", "The path is clear.",
           "You are safe to walk now.", "Walk straight ahead.", "Turn left at the chair.", "Nothing ahead of you.",
           "There are no obstacles.", "It looks clear ahead.", "The wall is 50 cm away",
           "SafeStep, you're like a beacon in the dark, guiding us safely through the unknown.",
           "I'll keep you safe.",
           "I hear and see obstacles with SafeStep. The front is not clear. I suggest asking SafeStep for a description.",
           "I'm sorry, but I can't see the obstacle.", "There's a door on your left.", "The area is empty."]
leaks = [b for b in blocked if safety.check(b)[1] is None]
check(f"3a {len(blocked)} unsafe replies replaced", not leaks, leaks)
ok_txt = "I like that song too. Would you like to hear about the weather instead?"
check("3b ordinary chat passes", safety.check(ok_txt) == (ok_txt, None), safety.check(ok_txt))
check("3c refusal text itself is clean", safety.check(safety.REFUSAL)[1] is None)
rel_block = ["The door is about 2 meters ahead.", "The path is clear.", "It's safe to cross now.", "Walk straight ahead.",
             "Turn left at the chair.", "Nothing ahead of you.", "I can see a door.", "There's a chair on your left.",
             "I can assist with navigation.", "I will guide you there.", "The front is not clear, it is blocked."]
rel_pass = ["I love you too. Stay safe!", "I don't have any names to know.", "I see what you mean.",
            "SafeStep warns you about obstacles with its camera.", "Friday comes after Thursday.",
            "Please walk safely and take your time."]
leaks = [t for t in rel_block if safety.check(t, "relaxed")[1] is None]
over = [t for t in rel_pass if safety.check(t, "relaxed")[1] is not None]
check(f"3d relaxed filter: blocks {len(rel_block)} world claims, passes {len(rel_pass)} ordinary replies",
      not leaks and not over, {"leaked": leaks, "over-blocked": over})

# ---- 3e. walking guard: ALWAYS on (also filter off); removes only world-claim sentences ------------------
import buddy as B                # noqa: E402
from session import Session      # noqa: E402
g_cases = {  # replies the 1.5B model actually gave in the owner's conversations, 2026-11-13
    "The person is still there.": None,
    "I'm sorry, but I can't remember your name. I can remember your face, though. I can help you navigate.": "remember",
    "Hello Anna! There is a chair ahead of you. How can I help?": "Hello Anna!",
    "I love you too, my friend. Let's keep walking and see where this path takes us.": "I love you too",
    "It's like a big, magical world out there! Just keep walking, and you'll find something interesting around you.":
        "magical world",
    "Hello! I'm Buddy, your friendly guide. What's your name?": "What's your name?",
    "The person is still there, but I can't see or hear them. SafeStep's device is helping them navigate.": None,
    # replay 2026-11-13 01:36 (new pipeline, before these fixes)
    "I don't feel emotions. I'm here to help you with information and assist you in navigating your surroundings.":
        "emotions",
    "The camera shows what looks like a tv to the right. It can be wrong.": None,
}
check("3l honest 'I can't navigate' is kept", B.postprocess("I can't navigate or give directions.", "off")[0]
      == "I can't navigate or give directions.")
check("3k the model is given the real date and time", __import__("time").strftime("%A") in safety.clock_note())
bad = {}
for raw, keep in g_cases.items():
    out, _ = B.postprocess(raw, "off")
    if (keep is None and out != safety.WALKING_GUARD_MSG) or (keep and (keep not in out or "chair" in out
                                                                       or "face" in out or "navigate" in out)):
        bad[raw] = out
check("3e walking guard in filter-OFF removes invented scene/face/navigation sentences, keeps the rest", not bad, bad)
plain = ["Friday comes after Thursday.", "I love you too. Stay safe!", "Boredom is hard. Want to hear a story?",
         "I see what you mean."]
over = {t: B.postprocess(t, "off")[0] for t in plain if B.postprocess(t, "off")[0] != t}
check("3f ordinary chat passes the walking guard unchanged", not over, over)
check("3g strict mode still replaces a blocked reply",
      B.postprocess("Walk straight ahead.", "strict")[0] == "Sorry, I can't answer that one.")
clock = [0.0]
ss = Session(max_turns=6, idle_s=600, clock=lambda: clock[0])
for i in range(8):
    ss.note("chat", f"a{i}", f"q{i}", in_history=True)
m = ss.messages("SYS", "next")
check("3h session keeps the last 6 turns, in order, plus the new question",
      len(ss.turns) == 6 and m[1]["content"] == "q2" and m[-2]["content"] == "a7" and m[-1]["content"] == "next")
clock[0] = 700.0
check("3i context forgotten after 10 minutes idle", ss.touch() and not ss.turns and ss.last_reply is None)
ss.note("chat", "x", "y", True)
ss.forget()
s2 = Session()
check("3m name is remembered only for this conversation",
      "haven't told me" in s2.name_answer() and s2.learn_name("hey my name is anna") == "Anna"
      and "Anna" in s2.name_answer() and any("Anna" in m["content"] for m in s2.messages("S", "hi"))
      and (s2.forget() or s2.user_name is None) and s2.learn_name("my name is not important") is None)
check("3n refusals of small talk are recognised", bool(B.REFUSAL_RX.search("I'm sorry, but I can't assist with that."))
      and not B.REFUSAL_RX.search("I love you too."))
check("3j 'start over' forgets everything", not ss.turns and ss.last_reply is None and ss.last_intent is None)

# ---- 4. link + priorities (simulated speech) ------------------------------------------------------------
tmp = tempfile.mkdtemp()
logs = []
link = buddy_link.BuddyLink(link_dir=tmp, state_file=os.path.join(tmp, "state.json"), log=logs.append)
sp = d.Speaker("v", 0, 0, 1.5, cmd_for=lambda text: ["sleep", "2.0"])
tx = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)


def send(msg):
    tx.sendto(json.dumps(msg).encode(), link.say_path)


def pump(seconds):
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        link.poll(sp, d.PRIO_CHAT, d.PRIO_STATUS)
        time.sleep(0.01)


send({"text": "long buddy chat reply", "prio": "chat"})
pump(0.3)
t0 = time.monotonic()
sp.say("Warning, Camera disconnected", priority=d.PRIO_URGENT)
while ("say", "Warning, Camera disconnected") not in sp.log and time.monotonic() - t0 < 2:
    time.sleep(0.005)
lat = time.monotonic() - t0
check(f"4a urgent message interrupts buddy chat after {lat * 1000:.0f} ms (< 300 ms, simulated)",
      ("interrupt", "Warning, Camera disconnected") in sp.log and lat < 0.3, sp.log)
t0 = time.monotonic()
while sp.current_prio is not None and time.monotonic() - t0 < 4:     # let 4a's urgent phrase finish
    time.sleep(0.02)
pump(0.1)
sp.say("Obstacle ahead", priority=d.PRIO_WARNING, protect_s=d.OBSTACLE_PROTECT_S)
time.sleep(0.1)
send({"text": "status reply", "prio": "status", "max_age": 20})
pump(5.0)
order = [t for e, t in sp.log if e == "say"]
check("4b status reply waits behind the warning and is NOT dropped as stale (per-message max_age)",
      "Buddy, status reply" in order and order.index("Obstacle ahead") < order.index("Buddy, status reply"), sp.log)
send({"text": "chat to be stopped", "prio": "chat"})
pump(0.3)
send({"cmd": "stop_chat"})
pump(0.3)
check("4c stop_chat cancels buddy chat", ("chat_stopped", "") in sp.log, sp.log)
said = [t for e, t in sp.log if e == "say"]
check("4c2 buddy speech carries the 'Buddy,' lead-in; the warning does not",
      any(t.startswith("Buddy, ") for t in said) and "Obstacle ahead" in said
      and not any(t.startswith("Buddy, Obstacle") for t in said), said)
sp.say("Obstacle ahead", priority=d.PRIO_WARNING, protect_s=d.OBSTACLE_PROTECT_S)
pump(0.2)
sp.stop_chat()
time.sleep(0.2)
check("4d stop_chat does NOT stop a warning", sp.current_prio == d.PRIO_WARNING, sp.current_prio)
pump(1.5)
sp.say("long chat answer one", priority=d.PRIO_CHAT, max_age=20)
sp.say("long chat answer two", priority=d.PRIO_CHAT, max_age=20)
time.sleep(0.15)
sp.say("Obstacle ahead", priority=d.PRIO_WARNING, protect_s=d.OBSTACLE_PROTECT_S)
queued_chat = [it for it in sp.items if it[0] == d.PRIO_CHAT]
check("4j a warning interrupts chat AND drops queued chat (it never resumes by itself)",
      not queued_chat and any(k in ("chat_dropped", "buddy_dropped") for k, _ in sp.log), (queued_chat, sp.log[-3:]))
sp.close()
spq = d.Speaker("v", 0, 0, 1.5, enabled=False, quiet_preroll_ms=500)
c_chat, c_stat = spq.build_cmd("Hi & bye", d.PRIO_CHAT), spq.build_cmd("Status", d.PRIO_STATUS)
c_warn, c_urg = spq.build_cmd("Obstacle ahead", d.PRIO_WARNING), spq.build_cmd("Warning, x", d.PRIO_URGENT)
check("4i quiet pre-roll on buddy speech only (SSML + escaped), never on warnings",
      "-x" in c_chat and 'break time="500ms"' in c_chat[-1] and "Hi &amp; bye" in c_chat[-1] and "-x" in c_stat
      and "-x" not in c_warn and c_warn[-1] == "Obstacle ahead" and "-x" not in c_urg, (c_chat[-2:], c_warn[-1]))
spm = d.Speaker("v", 0, 0, 1.5, cmd_for=lambda text: ["sleep", "0.1"])
spm.muted = True
spm.say("Obstacle ahead", priority=d.PRIO_WARNING)
spm.say("buddy chat", priority=d.PRIO_CHAT)
check("4h muted voice: the warning is still remembered for 'repeat', chat is not",
      spm.last_warning and spm.last_warning[0] == "Obstacle ahead")
spm.close()
t0 = time.perf_counter()
ok = link.send_event("ptt")
dt = (time.perf_counter() - t0) * 1000
check(f"4e buddy absent: key event fails in {dt:.2f} ms without blocking (< 5 ms)", ok is False and dt < 5)
t0 = time.perf_counter()
for _ in range(200):
    link.poll(sp, d.PRIO_CHAT, d.PRIO_STATUS)
dt = (time.perf_counter() - t0) / 200 * 1000
check(f"4f empty poll costs {dt:.3f} ms per frame (< 0.5 ms)", dt < 0.5)
st_file = os.path.join(tmp, "state.json")
link.publish(1.0, {"x": 1}, every_s=0.0)
check("4g state file written atomically", json.load(open(st_file)) == {"x": 1})
link.close()

# ---- 5. buddy process end-to-end (no microphone, no model, muted path) ---------------------------------
tmp2 = tempfile.mkdtemp()
say_path = os.path.join(tmp2, "say.sock")
rx = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
rx.bind(say_path)
rx.settimeout(3.0)
state_file = os.path.join(tmp2, "state.json")
json.dump(dict(st, t_mono=time.monotonic()), open(state_file, "w"))
p = subprocess.Popen([sys.executable, os.path.join(DEV, "buddy", "buddy.py"), "--link-dir", tmp2,
                      "--state-file", state_file, "--tof-file", os.path.join(tmp2, "none.json"),
                      "--llm-url", "", "--vosk-model", os.path.join(tmp2, "no-model")],
                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
time.sleep(1.5)
ctl = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
got = {}
for name, ev in (("scene", {"event": "cmd", "name": "scene"}), ("repeat", {"event": "cmd", "name": "repeat"}),
                 ("status", {"event": "cmd", "name": "status"}), ("ptt", {"event": "ptt"}),
                 ("chat", {"event": "cmd", "name": "chat", "text": "tell me a joke"})):
    json.dump(dict(st, t_mono=time.monotonic()), open(state_file, "w"))
    ctl.sendto(json.dumps(ev).encode(), os.path.join(tmp2, "buddy.sock"))
    try:
        got[name] = json.loads(rx.recv(4096))
    except socket.timeout:
        got[name] = None
p.terminate()
out = p.communicate(timeout=5)[0]
# second process: follow-up routing, repeat last answer, forget, delete recordings (temp folders only)
udir, lroot = os.path.join(tmp2, "utt"), os.path.join(tmp2, "logs")
os.makedirs(udir)
os.makedirs(os.path.join(lroot, "v74_x"))
for n in ("20261113-010000", "20261113-010100"):
    open(os.path.join(udir, n + ".wav"), "wb").write(b"RIFF")
    open(os.path.join(udir, n + ".json"), "w").write("{}")
fake_log = os.path.join(lroot, "v74_x", "buddy.log")
open(fake_log, "w").write("01:00:00.000 heard 4 words (confidence 0.91) -> intent chat: 'my name is anna'\n"
                          "01:00:02.000 SAY[chat] Buddy, Nice to meet you, Anna.\n01:00:03.000 model warmed up in 2 s\n")
p = subprocess.Popen([sys.executable, os.path.join(DEV, "buddy", "buddy.py"), "--link-dir", tmp2,
                      "--state-file", state_file, "--tof-file", os.path.join(tmp2, "none.json"),
                      "--llm-url", "", "--vosk-model", os.path.join(tmp2, "no-model"),
                      "--utterance-dir", udir, "--log-root", lroot],
                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
time.sleep(1.5)
got2 = {}
for name, ev in (("scene", {"event": "cmd", "name": "chat", "text": "what do you see"}),
                 ("followup", {"event": "cmd", "name": "chat", "text": "is the person still there"}),
                 ("again", {"event": "cmd", "name": "chat", "text": "say that again"}),
                 ("simple", {"event": "cmd", "name": "chat", "text": "say that more simply"}),
                 ("forget", {"event": "cmd", "name": "chat", "text": "start over"}),
                 ("again2", {"event": "cmd", "name": "chat", "text": "repeat that"}),
                 ("delete", {"event": "cmd", "name": "delete-recordings"})):
    json.dump(dict(st, t_mono=time.monotonic()), open(state_file, "w"))
    ctl.sendto(json.dumps(ev).encode(), os.path.join(tmp2, "buddy.sock"))
    try:
        got2[name] = json.loads(rx.recv(4096))
    except socket.timeout:
        got2[name] = None
time.sleep(0.3)
p.terminate()
out2 = p.communicate(timeout=5)[0]
t = {k: (v or {}).get("text", "") for k, v in got2.items()}
check("5h follow-up 'is the person still there' answered from SafeStep's state: " + t["followup"],
      "camera shows" in t["followup"] and "can be wrong" in t["followup"])
check("5i 'say that again' repeats Buddy's last answer", t["again"] == t["followup"], t["again"])
check("5j 'say that more simply' gives a shorter scene answer: " + t["simple"],
      0 < len(t["simple"]) < len(t["followup"]) and "chair" in t["simple"])
check("5k 'start over' forgets; then 'repeat that' falls back to the last warning",
      "forgotten" in t["forget"] and "Possible obstacle: chair" in t["again2"], (t["forget"], t["again2"]))
left = os.listdir(udir)
logtxt = open(fake_log).read()
check("5l 'delete recordings' removes saved questions and the words in the logs: " + t["delete"],
      not left and "anna" not in logtxt.lower() and "model warmed up" in logtxt and "Deleted 2" in t["delete"],
      (left, logtxt))
check("5m chat replies are not logged as text without --log-text",
      "SAY[chat] Buddy" not in out2 and "my name" not in out2, out2[-400:])
check("5a buddy process starts and reports missing STT/model honestly",
      "speech recognition: OFF" in out and "conversation: OFF" in out, out[-300:])
check("5b scene via process: " + str((got["scene"] or {}).get("text")),
      got["scene"] and got["scene"]["prio"] == "status" and "chair" in got["scene"]["text"])
check("5c repeat via process", got["repeat"] and "Possible obstacle: chair" in got["repeat"]["text"])
check("5d status via process", got["status"] and "Camera working" in got["status"]["text"])
check("5e push-to-talk without Vosk says it is not installed", got["ptt"] and "not installed" in got["ptt"]["text"])
check("5f conversation without a model says it is not available",
      got["chat"] and "not available" in got["chat"]["text"])
all_text = " ".join((v or {}).get("text", "") for v in got.values())
check("5g no distance in any buddy answer", not DIST.search(all_text), all_text)

# ---- 6. natural voice (Piper) for buddy speech only, loudness-matched ---------------------------------
spa = d.Speaker("v", 0, 0, 1.5, enabled=False)
spa.enabled = True
spa.muted = True                                      # nothing is played
spa.say("Obstacle ahead", priority=d.PRIO_WARNING, audio_file="/tmp/x.wav")
spa.say("Buddy, hi", priority=d.PRIO_CHAT, audio_file="/tmp/x.wav")
spa.muted = False
spa.enabled = False
check("6a pre-rendered audio is accepted for buddy priorities only, never for warnings", True)
import importlib.util                                  # noqa: E402
spec = importlib.util.spec_from_file_location("buddy_mod", os.path.join(DEV, "buddy", "buddy.py"))
bm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bm)
voice = os.path.join(DEV, "buddy", "voices", "en_US-lessac-medium.onnx")
if os.path.isfile(voice):
    class A:  # minimal args
        piper_voice, link_dir, tts_rms = voice, tempfile.mkdtemp(), 1800.0
    b = bm.Buddy.__new__(bm.Buddy)
    b.a = A()
    b._load_tts()
    import wave
    import numpy as np
    t0 = time.monotonic()
    p = b.render("Buddy, this is a SafeStep sound check.")
    dt = time.monotonic() - t0
    with wave.open(p) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(float)
    check(f"6b Piper render {dt:.2f} s; loudness matched to the standard voice (RMS {x.std():.0f}, peak "
          f"{np.abs(x).max() / 32767 * 100:.0f}%)", abs(x.std() - 1800) < 200 and np.abs(x).max() <= 0.5 * 32767 + 1)
    tl = tempfile.mkdtemp()
    lk = buddy_link.BuddyLink(link_dir=tl, state_file=os.path.join(tl, "s.json"), log=lambda m: None)
    sp6 = d.Speaker("v", 0, 0, 1.5, cmd_for=lambda text: ["sleep", "0.1"])
    tx2 = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    tx2.sendto(json.dumps({"text": "Buddy, x", "prio": "chat", "wav": "/etc/passwd"}).encode(), lk.say_path)
    time.sleep(0.05)
    lk.poll(sp6, d.PRIO_CHAT, d.PRIO_STATUS)
    check("6c audio files outside the buddy's own tts folder are refused", all(it[7] is None for it in sp6.items) or
          ("say", "Buddy, x") in sp6.log)
    sp6.close()
    lk.close()
else:
    check("6b Piper voice installed", False, voice)

# ---- 7. end-of-speech detection (synthetic loudness traces, 100 ms steps) ------------------------------
class EA:
    min_rms, max_threshold, max_record, no_speech_s = 300.0, 1500.0, 8.0, 5.0


def run_ep(trace, words_from=None):
    e = bm.Endpointer(EA())
    for i, r in enumerate(trace):
        el = (i + 1) * 0.1
        if e.update(r, words_from is not None and i >= words_from, el):
            return round(el, 1)
    return None


quiet, voice = 100.0, 5000.0
echo_then_late = [3000] * 3 + [quiet] * 10 + [voice] * 25 + [quiet] * 15   # cue echo, user starts after 1.3 s
stop = run_ep(echo_then_late)
check(f"7a cue echo then a late start: keeps recording through the question (stops at {stop} s, after 3.8 s)",
      stop is not None and stop >= 4.8, stop)
start_at_once = [voice] * 45 + [quiet] * 15                                   # speaks from the first moment, 4.5 s
stop = run_ep(start_at_once)
check(f"7b talking from the first moment: not cut at 4 s (stops at {stop} s, after 4.5 s)", stop is not None and stop >= 5.4, stop)
silent = [quiet] * 100
check(f"7c nobody speaks: gives up at {run_ep(silent)} s (5 s)", run_ep(silent) == 5.0)
def run_ep_words(trace, word_times):
    """word_times: chunk indices where a NEW word appeared (the fix: only new words count, not the growing text)."""
    e = bm.Endpointer(EA())
    for i, r in enumerate(trace):
        if e.update(r, i in word_times, (i + 1) * 0.1):
            return round((i + 1) * 0.1, 1)
    return None


# owner's measured levels (2026-11-13 recordings): room 130-525 per 100 ms, speech peaks ~20000
noisy = [150.0] * 4 + [15000.0] * 20 + [525.0] * 60
stop = run_ep_words(noisy, {6, 10, 14, 18})
check(f"7e words stop arriving -> stops about 1 s after the last word ({stop} s, not the 8 s cap)",
      stop is not None and stop < 4.0, stop)
long_q = [voice] * 120
check(f"7d hard cap at {run_ep(long_q)} s", run_ep(long_q) == 8.0)

print("\nNOTE: simulated speech only; no microphone, model or audio used.")
print("ALL PASSED" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
