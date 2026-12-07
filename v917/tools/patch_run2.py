#!/usr/bin/env python3
"""v9.17 fix 2 after the 25 Nov run: SafeStep must not need a display at all.
  detect_demo.py  if no window can be opened it carries on WITHOUT a picture (warnings and sound unchanged)
  start.sh        its own display is optional: checked for staying alive, retried, and never a reason not to start
  stop.sh         --keep-display leaves SafeStep's own display open (used by start.sh's clean-up)
Run from the v917 folder: python tools/patch_run2.py"""


def sub(p, old, new, n=1):
    s = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
    assert s.count(old) == n, (p, old[:60], s.count(old))
    open(p, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))


d = "src/detect_demo.py"
sub(d, r'''    win = "SafeStep detection demo"
    cv2.namedWindow(win, cv2.WINDOW_NORMAL)
    if args.fullscreen:
        cv2.setWindowProperty(win, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)
    else:
        cv2.resizeWindow(win, 1152, 648)
''', r'''    win = "SafeStep detection demo"
    # v9.17 (25 Nov run): without a TV / desktop login there may be no display. The picture is only for people
    # watching; warnings, sensors and Buddy do not need it. So: no window -> carry on without one.
    try:
        cv2.namedWindow(win, cv2.WINDOW_NORMAL)
        if args.fullscreen:
            cv2.setWindowProperty(win, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)
        else:
            cv2.resizeWindow(win, 1152, 648)
    except cv2.error as e:
        win = None
        print(f"{ts()} DISPLAY: no window could be opened ({str(e).strip().splitlines()[-1][-70:]}); running WITHOUT "
              f"a picture. Warnings, sensors and Buddy are unchanged. Stop with stop.sh.", flush=True)
''')
sub(d, r'''            if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                break
            continue''', r'''            if win is not None and cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                break
            continue''')
sub(d, r'''        cv2.imshow(win, frame)
        frames += 1
        key = cv2.waitKey(1) & 0xFF
''', r'''        frames += 1
        if win is not None:
            cv2.imshow(win, frame)
            key = cv2.waitKey(1) & 0xFF
        else:
            key = 255
''')

s = "src/stop.sh"
sub(s, r'''if [ -f /tmp/safestep/xorg1.pid ]; then''', r'''if [ -f /tmp/safestep/xorg1.pid ] && [[ " $* " != *" --keep-display "* ]]; then''')

t = "src/start.sh"
txt = open(t, encoding="utf-8", newline="").read().replace("\r\n", "\n")
a = txt.index("# v9.17: no TV, no desktop login needed.")
b = txt.index("# (opened AFTER the clean-up above")
b = txt.index("\n", b) + 1
new = r'''# v9.17: no TV, no desktop login needed. Without a desktop session there is no display :1, so try to open our own
# (kept open across restarts; closed by stop.sh). If that fails too, SafeStep still starts: it then runs without a
# picture (25 Nov: the display had been a reason for the detector not to start).
xalive() { [ -S /tmp/.X11-unix/X1 ] && DISPLAY=:1 timeout 5 xdpyinfo > /dev/null 2>&1; }
if xalive; then
  echo "DISPLAY: using the existing display :1"
else
  mkdir -p /tmp/safestep
  for try in 1 2 3; do
    setsid nohup Xorg :1 vt8 -noreset -nolisten tcp > /tmp/safestep/xorg1.log 2>&1 < /dev/null &
    echo $! > /tmp/safestep/xorg1.pid
    for i in $(seq 1 12); do xalive && break; kill -0 "$(cat /tmp/safestep/xorg1.pid)" 2>/dev/null || break; sleep 0.5; done
    sleep 1
    xalive && break
    kill "$(cat /tmp/safestep/xorg1.pid)" 2>/dev/null; sleep 2
  done
  if xalive; then echo "DISPLAY: no desktop login found; opened SafeStep's own display :1"
  else echo "DISPLAY: none available (no TV / login). SafeStep runs WITHOUT a picture; warnings and Buddy are unchanged."
       rm -f /tmp/safestep/xorg1.pid; fi
fi
'''
txt = txt[:a] + new + txt[b:]
assert txt.count('"$P/stop.sh" --quiet\n') == 1
txt = txt.replace('"$P/stop.sh" --quiet\n', '"$P/stop.sh" --quiet --keep-display\n')
open(t, "w", encoding="utf-8", newline="\n").write(txt)
print("patched")
