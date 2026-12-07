#!/bin/bash
# Install (NOT enable) the RC autostart user service. --enable also enables it for the next login (owner decision).
# No sudo, nothing outside ~/.config is changed. Undo: uninstall_rc90.sh
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
U=~/.config/systemd/user
mkdir -p "$U" ~/.config/safestep
cp "$HERE/safestep_rc90.service" "$U/safestep_rc90.service"
[ -f ~/.config/safestep/autostart_rc90.env ] || cp "$HERE/autostart_rc90.env" ~/.config/safestep/autostart_rc90.env
systemd-analyze --user verify "$U/safestep_rc90.service" && echo "unit file verified"
systemctl --user daemon-reload
if [ "${1:-}" = "--enable" ]; then
  systemctl --user disable safestep.service 2>/dev/null || true
  systemctl --user enable safestep_rc90.service
  echo "ENABLED rc90 for the next graphical login (v7.5 autostart disabled if it was enabled)"
else
  echo "installed but NOT enabled"
fi
