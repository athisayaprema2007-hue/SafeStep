#!/bin/bash
# v9.2: run every test of ONE build and say exactly what was tested. No camera, GPU model, microphone or sound.
#   run_tests_v92.sh [BUILD_DIR] [OUT_DIR]
# A test passes only if its exit status is 0. Exit status 3 = it loaded code from another build.
B=$(realpath "${1:-$(dirname "$(dirname "$(realpath "$0")")")}")
OUT=${2:-$HOME/safestep/checks/audit_v93/after}
HIST="test_v76.py test_ports.py test_regress_v80.py"     # cross-version / historical on purpose: not run here
mkdir -p "$OUT"; rm -f "$OUT"/*.log "$OUT"/SUMMARY.txt
cd "$B/tests" || exit 2
{
echo "BUILD $B   $(date '+%Y-%m-%d %H:%M:%S')"
for f in detect_demo.py hazard_layer.py supervisor.py voice_cache.py obstacle_proposals.py prio_shadow.py depth_est.py buddy_link.py; do
  echo "SHA256 $(sha256sum "$B/$f" | cut -c1-64)  $f"
done
pass=0; fail=0; wrong=0
for t in test_*.py; do
  case " $HIST " in *" $t "*) echo "SKIP  $t (historical / cross-version)"; continue;; esac
  SAFESTEP_BUILD="$B" timeout 900 python3 "$t" > "$OUT/${t%.py}.log" 2>&1; rc=$?
  last=$(grep -v "^PROVENANCE\|^BUILD ROOT" "$OUT/${t%.py}.log" | tail -1 | cut -c1-70)
  nf=$(grep -c "^FAIL" "$OUT/${t%.py}.log")
  other=$(grep -c "OTHER BUILD" "$OUT/${t%.py}.log")
  prov=$(grep -c "^PROVENANCE" "$OUT/${t%.py}.log")
  if [ $rc -eq 0 ] && [ "$nf" -eq 0 ] && [ "$other" -eq 0 ] && [ "$prov" -gt 0 ]; then pass=$((pass+1)); st=PASS; else fail=$((fail+1)); st=FAIL; fi
  [ $rc -eq 3 ] || [ "$other" -gt 0 ] && wrong=$((wrong+1))
  echo "$st  $t  exit=$rc  FAIL-lines=$nf  other-build-modules=$other  provenance-lines=$prov  | $last"
  grep "^FAIL" "$OUT/${t%.py}.log" | cut -c1-260 | sed 's/^/        /'
done
echo "TOTAL test files: pass $pass, fail $fail, loaded another build $wrong"
echo "$fail $wrong" > "$OUT/.status"
echo RUN_DONE
} > "$OUT/SUMMARY.txt" 2>&1
# v9.3 R4: the runner's own exit status carries the result (a test with no provenance counts as failed above)
read -r FAILED WRONG < "$OUT/.status"
rm -f "$OUT/.status"
[ "${FAILED:-1}" -eq 0 ] && [ "${WRONG:-1}" -eq 0 ] || exit 1
exit 0
