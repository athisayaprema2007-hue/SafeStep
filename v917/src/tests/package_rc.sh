#!/bin/bash
# Package the v9.0 RC: code checksums, dependency record, backup archive (code + docs + test logs, NO camera images).
set -eu
cd ~/safestep
STAMP=$(date +%Y%m%d-%H%M)
(cd rc_v90 && find . -type f \( -name "*.py" -o -name "*.sh" -o -name "*.service" -o -name "*.env" -o -name "*.md" \) \
   -not -path "./logs/*" -not -path "./tests/__pycache__/*" -not -path "./buddy/models/*" -not -path "./buddy/voices/*" \
   | sort | xargs sha256sum > SHA256SUMS_rc90.txt)
O=rc_v90/DEPENDENCIES_RC90.txt
{ echo "# SafeStep v9.0 RC dependency / model record, $(date "+%F %T")"
  echo "## system"; head -1 /etc/nv_tegra_release; uname -r; python3 --version
  echo "## python packages"
  python3 -c "import numpy, cv2, tensorrt; print('numpy', numpy.__version__); print('opencv', cv2.__version__); print('tensorrt', tensorrt.__version__)"
  echo "## models and engines (sha256)"; sha256sum models/*.engine models/depth/*.engine 2>/dev/null || true
  echo "## buddy voices / models (names)"; ls rc_v90/buddy/models rc_v90/buddy/voices 2>/dev/null || true
  echo "## RC code: see SHA256SUMS_rc90.txt"; } > $O 2>&1
mkdir -p ~/safestep-backups
T=~/safestep-backups/safestep-rc_v90-$STAMP.tgz
tar czf $T --exclude="rc_v90/logs" --exclude="rc_v90/tests/__pycache__" --exclude="*.jpg" --exclude="*.png" \
    rc_v90 docs/PROPOSALS_V79.md docs/HAZARD_V80_V81.md docs/RC_V90_HANDOVER.md 2>/dev/null || \
tar czf $T --exclude="rc_v90/logs" --exclude="rc_v90/tests/__pycache__" --exclude="*.jpg" --exclude="*.png" rc_v90
sha256sum $T | tee $T.sha256
echo "images in archive: $(tar tzf $T | grep -ciE '\.(jpg|png)$' || true)"
