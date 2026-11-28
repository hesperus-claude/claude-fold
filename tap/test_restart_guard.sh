#!/usr/bin/env bash
# tap-restart-when-idle.sh must only ever kill the tap. It finds "the tap" by the port: if some other program is
# listening there, it must leave it alone and say so. Run: bash tap/test_restart_guard.sh
# Isolated: a spare 127.0.0.1 port, temp files, and a tmux shim on a private socket (the script reads panes).
set -u
HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
W="$(mktemp -d "${TMPDIR:-/tmp}/tapguard.XXXXXX")"; mkdir -p "$W/shim"
printf '#!/bin/sh\nexec "%s" -S "%s" "$@"\n' "$(command -v tmux || echo false)" "$W/s" > "$W/shim/tmux"; chmod +x "$W/shim/tmux"
port=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
python3 -m http.server "$port" --bind 127.0.0.1 --directory "$W" > /dev/null 2>&1 & BY=$!
cleanup() {
  kill "$BY" 2>/dev/null
  # if the script wrongly started a tap on the port, stop that one process (by pid, and only if it is a tap)
  p=$(ss -ltnp 2>/dev/null | grep "127.0.0.1:$port " | grep -o 'pid=[0-9]*' | head -1 | cut -d= -f2)
  [ -n "$p" ] && grep -qa token-tap.py "/proc/$p/cmdline" 2>/dev/null && kill "$p"
  rm -rf "$W"
}
trap cleanup EXIT
for _ in $(seq 20); do ss -ltn 2>/dev/null | grep -q "127.0.0.1:$port " && break; sleep 0.2; done
PATH="$W/shim:$PATH" TAP_ENV_FILE=/dev/null TAP_PORT="$port" QUIET=0 TAP_DELTAS="$W/deltas.jsonl" TAP_LOG_DIR="$W" \
  bash "$HERE/tap-restart-when-idle.sh" > "$W/out" 2>&1; rc=$?
fail=0
if kill -0 "$BY" 2>/dev/null; then echo "PASS a program that is not the tap is left running on the port"; else echo "FAIL the script killed a program that was not the tap"; fail=1; fi
if [ "$rc" != 0 ] && grep -q "not token-tap" "$W/out" "$W/tap-restart.log" 2>/dev/null; then echo "PASS …and the script says why and exits non-zero"; else echo "FAIL expected a refusal (rc=$rc)"; fail=1; fi
exit $fail
