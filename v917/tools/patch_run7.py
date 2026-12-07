def sub(p, old, new, n=1):
    s = open(p, encoding="utf-8", newline="").read().replace("\r\n", "\n")
    assert s.count(old) == n, (p, old[:70], s.count(old))
    open(p, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))

d = "src/detect_demo.py"
sub(d, '''        buddys = priority == PRIO_CHAT or (priority == PRIO_STATUS and audio_file is not None)
''', '''        if priority >= PRIO_WARNING and getattr(self, "warnings_off", False):
            self._notify(on_result, "dropped:muted")     # Buddy test mode (owner 25 Nov): warnings logged, not spoken
            return
        buddys = priority == PRIO_CHAT or (priority == PRIO_STATUS and audio_file is not None)
''')
sub(d, '''    speaker.buddy_resume = bool(args.buddy_resume)
''', '''    speaker.buddy_resume = bool(args.buddy_resume)
    # Buddy test mode (owner 25 Nov): SAFESTEP_QUIET_WARNINGS=1 -> warnings are decided and logged but NOT spoken.
    # Only for testing Buddy at a desk. Never for walking. Off unless the variable is set (demo.sh buddytest).
    speaker.warnings_off = os.environ.get("SAFESTEP_QUIET_WARNINGS") == "1"
    if speaker.warnings_off:
        print(f"{ts()} WARNING SPEECH OFF (Buddy test mode): obstacle, sensor and water warnings are NOT spoken. "
              f"Not for walking.", flush=True)
''')
t = "tools/demo.sh"
sub(t, '''  plain) shift;''', '''  buddytest) shift; cd "$B" && SAFESTEP_QUIET_WARNINGS=1 bash start.sh --hazard-speak --sink-volume 100 --guide --converse "$@" ;;
  plain) shift;''')
sub(t, '''#   demo.sh plain ''', '''#   demo.sh buddytest               like start, but warnings are NOT spoken (desk test of Buddy only; not for walking)
#   demo.sh plain ''')
sub(t, '''sed -n 2,9p''', '''sed -n 2,10p''')
print("patched")
