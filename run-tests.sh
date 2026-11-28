#!/usr/bin/env bash
# Run every test in this repository. Nothing here touches a live session, a running tap or the network: the relay
# smoke test binds spare ports on 127.0.0.1 and talks to a fake upstream. Temp files go to $TMPDIR.
set -u
cd "$(dirname "$(readlink -f "$0")")"
fail=0
for t in mod/test/*.cjs; do
  # caps-lines.cjs checks real caps.json files passed as arguments; with none it has nothing to check
  [ "$(basename "$t")" = caps-lines.cjs ] && continue
  out=$(node "$t" mod/hooks/register.js 2>&1); rc=$?
  printf '%-34s %s\n' "$(basename "$t")" "$([ $rc = 0 ] && echo ok || echo FAILED)"
  [ $rc = 0 ] || { fail=1; printf '%s\n' "$out" | grep -v '^PASS' | head -20; }
done
run() { local name=$1; shift; out=$("$@" 2>&1); rc=$?; printf '%-34s %s\n' "$name" "$([ $rc = 0 ] && echo ok || echo FAILED)"; [ $rc = 0 ] || { fail=1; printf '%s\n' "$out" | tail -20; }; }
run tap-agrees-bundled.py python3 -I mod/test/tap-agrees-bundled.py tap
run test_fold_apply.py python3 tap/test_fold_apply.py
run test_fold_shards.py python3 tap/test_fold_shards.py mod/hooks/register.js
run test_tap_bookkeeping.py python3 tap/test_tap_bookkeeping.py
run test_token_tap_side_lane.py python3 tap/test_token_tap_side_lane.py
run test_relay_smoke.py python3 tap/test_relay_smoke.py
run test_restart_guard.sh bash tap/test_restart_guard.sh
[ $fail = 0 ] && echo "all tests passed" || echo "SOME TESTS FAILED"
exit $fail
