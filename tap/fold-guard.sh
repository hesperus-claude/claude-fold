#!/bin/bash
# fold-guard.sh <transcript.jsonl | session-id> — exit 3 if that session has folded memories.
# Call it, don't source it. Folded memories live in <state dir>/s/<sid>/, keyed by session id and anchored to that
# transcript's text, so anything that rewrites the transcript or moves the session to a new id silently orphans them.
# Put this in front of such a tool. Override, deliberately and out loud: FORCE_TRIM_FOLDED=1.
arg="${1:?usage: fold-guard.sh <transcript.jsonl|session-id>}"
sid="$(basename "$arg" .jsonl)"
FOLD_DIR="${TAP_FOLD_DIR:-${FOLD_DIR:-$HOME/.claude/fold-mod}}"
specs="$FOLD_DIR/s/$sid/fold-specs.json"
[ -f "$specs" ] || exit 0
# either layout (one array, or the sharded index); unreadable counts as "has memories" (fail safe)
n="$(python3 -c 'import os,sys; sys.path.insert(0, sys.argv[1]); import fold_apply; print(len(fold_apply.load_list(os.path.dirname(sys.argv[2]), "fold-specs.json")))' "$(dirname "$(readlink -f "$0")")" "$specs" 2>/dev/null || echo 1)"
[ "$n" = "0" ] && exit 0
if [ "${FORCE_TRIM_FOLDED:-}" = "1" ]; then echo "fold-guard: $sid has $n folded memories; FORCE_TRIM_FOLDED=1, going ahead" >&2; exit 0; fi
echo "fold-guard: REFUSED. Session $sid has $n folded memories ($FOLD_DIR/s/$sid/). Rewriting its transcript or moving it to a new id would orphan them. Override: FORCE_TRIM_FOLDED=1." >&2
exit 3
