#!/bin/bash
# Remove the RC autostart (rollback). To autostart v7.5 instead: ~/safestep/autostart/install_autostart.sh --enable
systemctl --user disable --now safestep_rc90.service 2>/dev/null || true
rm -f ~/.config/systemd/user/safestep_rc90.service
systemctl --user daemon-reload
echo "rc90 autostart removed"
