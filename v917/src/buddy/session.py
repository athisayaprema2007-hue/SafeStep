"""Conversation context for ONE session, kept in RAM only (owner 2026-11-13: keep context across turns;
ask before adding any persistent personal memory - none is added here).

- the last `max_turns` question/answer pairs go to the model, so follow-ups ("and the day after?") work;
- forgotten after `idle_s` without talking, on "start over", or when the buddy restarts;
- remembers the last thing Buddy said (for "repeat" / "say that simply") and the last intent and its time
  (scene follow-ups are routed back to SafeStep's state, never to the model).
"""
import re
import time
from collections import deque


class Session:
    def __init__(self, max_turns=6, idle_s=600.0, clock=time.monotonic):
        self.max_turns, self.idle_s, self.clock = max_turns, idle_s, clock
        self.forget()

    def forget(self):
        self.turns = deque(maxlen=self.max_turns)   # (user_text, buddy_reply)
        self.last_reply = None                      # last thing Buddy answered (not cues like "Listening.")
        self.last_intent, self.t_intent = None, -1e9
        self.user_name = None                       # only if the user says it in THIS conversation
        self.t_active = self.clock()

    NAME_RX = re.compile(r"\b(?:my name is|my name's|call me|i am called|i'm called)\s+([a-z][a-z'-]{1,20})\b", re.I)
    NOT_NAMES = {"not", "no", "buddy", "the", "a", "what", "is", "it"}

    def learn_name(self, text):
        """'my name is anna' -> 'Anna' (RAM only, forgotten with the conversation). Returns the name or None."""
        m = self.NAME_RX.search(text or "")
        if m and m.group(1).lower() not in self.NOT_NAMES:
            self.user_name = m.group(1).capitalize()
            return self.user_name
        return None

    def name_answer(self):
        if self.user_name:
            return f"You told me your name is {self.user_name}."
        return ("You haven't told me your name in this conversation. I only remember things while we're "
                "talking, and I forget them when the conversation ends.")

    def touch(self):
        """Call at the start of every user turn. Returns True if the old context expired."""
        now = self.clock()
        expired = bool(self.turns or self.last_reply) and now - self.t_active > self.idle_s
        if expired:
            self.forget()
        self.t_active = now
        return expired

    def since_intent(self):
        return self.clock() - self.t_intent

    def note(self, intent, reply=None, user_text=None, in_history=False):
        self.last_intent, self.t_intent = intent, self.clock()
        if reply:
            self.last_reply = reply
        if in_history and user_text and reply:
            self.turns.append((user_text, reply))
        self.t_active = self.clock()

    def messages(self, system, text, extra_system=None):
        msgs = [{"role": "system", "content": system}]
        for u, b in self.turns:
            msgs += [{"role": "user", "content": u}, {"role": "assistant", "content": b}]
        if extra_system:
            msgs.append({"role": "system", "content": extra_system})
        if self.user_name:
            msgs.append({"role": "system", "content": f"The user's name is {self.user_name}."})
        msgs.append({"role": "user", "content": text[:500]})
        return msgs
