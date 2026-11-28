#!/bin/bash
# Restart the token tap with token-tap.env once the Claude session behind it has been idle QUIET seconds (no delta and
# no capture in that window, and the pane shows no running turn), so no in-flight request is cut.
# The tap is the session's only transport while ANTHROPIC_BASE_URL points at it: this never leaves it down.
HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
TAP_ENV_FILE="${TAP_ENV_FILE:-$HERE/token-tap.env}"
[ -f "$TAP_ENV_FILE" ] && . "$TAP_ENV_FILE"
PORT="${TAP_PORT:-8907}"; QUIET="${QUIET:-15}"
DELTAS="${TAP_DELTAS:-/tmp/token-deltas.jsonl}"; LOG="${TAP_LOG_DIR:-/tmp}/tap-restart.log"; OUT="${TAP_LOG_DIR:-/tmp}/token-tap.log"
tap_pid() { ss -ltnp 2>/dev/null | grep "127.0.0.1:$PORT " | grep -o 'pid=[0-9]*' | head -1 | cut -d= -f2; }
start() { (setsid python3 "$HERE/token-tap.py" --port "$PORT" --out "$DELTAS" >> "$OUT" 2>&1 &); }
echo "$(date '+%F %T') waiting for ${QUIET}s of quiet" >> "$LOG"
for i in $(seq 1 720); do   # up to an hour
  age=$(( $(date +%s) - $(stat -c %Y "$DELTAS" 2>/dev/null || echo 0) ))
  cap=$(ls -t "${TAP_CAPTURE_DIR:-/nonexistent}"/req-*.json 2>/dev/null | head -1); cage=$(( $(date +%s) - $(stat -c %Y "$cap" 2>/dev/null || echo 0) ))
  P=$(tmux list-panes -a -F '#{pane_id} #{pane_current_command}' 2>/dev/null | awk '$2=="claude"{print $1; exit}')
  busy=0; [ -n "$P" ] && tmux capture-pane -t "$P" -p 2>/dev/null | grep -qE "^\S \S+… \(|esc to interrupt" && busy=1
  if [ "$age" -ge "$QUIET" ] && [ "$cage" -ge "$QUIET" ] && [ "$busy" = 0 ]; then break; fi
  sleep 5
done
OLD=$(tap_pid)
# The pid comes from the PORT, so check it is the tap before killing it: anything can be listening there.
if [ -n "$OLD" ] && ! grep -qa "token-tap.py" "/proc/$OLD/cmdline" 2>/dev/null; then
  echo "$(date '+%F %T') port $PORT is held by pid $OLD, which is not token-tap.py: not killing it, not starting a tap" | tee -a "$LOG" >&2
  exit 1
fi
echo "$(date '+%F %T') quiet; restarting tap (old pid ${OLD:-none})" >> "$LOG"
[ -n "$OLD" ] && kill "$OLD"; sleep 1
start; sleep 3; NEW=$(tap_pid)
if [ -z "$NEW" ]; then
  echo "$(date '+%F %T') tap did not come up — retrying" >> "$LOG"
  start; sleep 4; NEW=$(tap_pid)
fi
echo "$(date '+%F %T') new pid ${NEW:-NONE}" >> "$LOG"
[ -n "$NEW" ]
