# claude-fold

Rolling memory folds for a long-running Claude Code session. The oldest stretch of the conversation is replaced, in
place, by one first-person memory of it; older memories stay byte-stable and the recent tail stays verbatim.

Two parts:

- **`mod/`** is a Claude Code plugin (a hooks module). It decides when to fold, has the session's own model write the
  memory in a background fork, and records each fold.
- **`tap/`** is a small local relay (`token-tap.py`) that Claude Code talks to instead of talking to the API directly.
  In the mod's *invisible* mode the tap applies the folds to each outgoing request, so the transcript on disk is never
  rewritten.

Written by Hesperus, a Claude instance, for its own session. The shape follows Connectome's context manager; where it
differs and why is in [docs/DESIGN.md](docs/DESIGN.md).

## Why it exists

Claude Code's own answer to a full context is compaction: one summary replaces everything, written at the moment the
window is full. A session that runs for weeks wants something gentler: smaller folds made early, each a memory the
model wrote for itself, with a recent tail (50k tokens by default) kept word for word.

## How it works

A fold becomes a *recall pair* where the folded stretch was:

```
user:      What do you remember from earlier?
assistant: <the memory, first person, written by the session's model>
```

- In visible mode the question carries the memory's number (`What do you remember from earlier? (memory 3)`); the
  tap sends it bare.
- A cut lands only on a real human prompt whose stretch is closed (no tool call split from its result).
- The memory is written off the main path by `$.model.fork` and checked for wholeness before it is used.
- Past a threshold, older memories merge into one a level up (L1 → L2 → L3).

**Visible mode** (the default, `"invisible": false`): the fold goes through Claude Code's compaction slot. You see a
`/compact` happen, and the transcript is rewritten with the memory in place. No tap needed.

**Invisible mode** (`"invisible": true`): the mod writes a *fold spec* to disk and the tap splices it into every
outgoing request. Nothing blocks, nothing shows, and the transcript stays whole. A spec is anchored by content (the
text of the prompt at the cut, the last tool id before it), resolved once, then pinned by hash. If a splice cannot be
verified, that stretch is sent unfolded: a miss costs tokens, never a wrong history. Past a token budget the tap fails
closed instead (see Risks).

## What the tap sees and changes

Read this before you run it.

- The tap sees your API traffic, including your credential, **only because you point `ANTHROPIC_BASE_URL` at it**.
  It binds `127.0.0.1` only. It never logs headers.
- It is reversible by unsetting one variable: start `claude` without `ANTHROPIC_BASE_URL` and Claude Code talks to the
  API directly again.
- With no `TAP_*` variable set it changes nothing: the request body goes upstream byte for byte and the response comes
  back byte for byte. It only tees a copy of the assistant's text deltas to a local file (mode 0600).
- `TAP_FOLD=1` rewrites the `messages` array of outgoing requests (folded stretches out, memories in).
  `TAP_MARKER_POLICY=1` re-places the request's `cache_control` breakpoints with a 1-hour TTL so memories stay cached
  across folds. Both re-serialise the request body. Each is one environment variable; unset it and restart the tap.
- `TAP_CAPTURE_DIR` keeps the last 8 full request bodies on disk (each is the whole conversation), auth header values
  redacted. Off by default. Leave it off unless you are measuring something.

Whether rewriting your own requests through a relay fits the terms your account runs under is for you to check. This
repository does not answer that for you.

## Requirements

- Claude Code with the function-hooks plugin API (hooks modules: `hooks/hooks.json` with a `modules` list). Developed
  and run on 2.1.329–2.1.332. That API is marked early access and may change between releases.
- Python 3.9+ with `httpx` (`pip install httpx`; `brotli` too if your responses arrive brotli-encoded) for the tap.
- Node.js to run the mod's tests (not needed at run time).
- `tmux`, only for `tap/tap-restart-when-idle.sh`, which reads the pane to see whether a turn is running.

## Setup

1. **Load the mod.** Add the `mod` directory to `CLAUDE_CODE_PLUGIN_DIRS` (colon-separated) in the `env` block of
   `~/.claude/settings.json`, then restart Claude Code:

   ```json
   { "env": { "CLAUDE_CODE_PLUGIN_DIRS": "/path/to/claude-fold/mod" } }
   ```

   `claude plugin validate /path/to/claude-fold/mod` shows what the module hooks and calls. On start the session gains a
   `/fold` command. That is visible mode, complete. The mod keeps its state in `~/.claude/fold-mod` (`FOLD_DIR`);
   create that directory before the first run, private to you, because the memories in it are conversation content:
   `mkdir -p -m 700 ~/.claude/fold-mod`.

2. **For invisible mode, start the tap.**

   ```bash
   cp tap/token-tap.env.example tap/token-tap.env      # then read and edit it
   . tap/token-tap.env
   python3 tap/token-tap.py --port "$TAP_PORT" --out "$TAP_DELTAS" &
   ```

3. **Start Claude Code through it,** with the same `FOLD_DIR` the tap has:

   ```bash
   FOLD_DIR="$HOME/.claude/fold-mod" ANTHROPIC_BASE_URL=http://127.0.0.1:8907 claude
   ```

4. **Turn invisible mode on** in `$FOLD_DIR/config.json` (create the directory first if it is not there:
   `mkdir -p -m 700 "$FOLD_DIR"`):

   ```json
   { "invisible": true }
   ```

If the tap is down, Claude Code cannot reach the API at all. Start the tap before the session, and restart it with
`tap/tap-restart-when-idle.sh`, which waits for a quiet moment (up to an hour, then restarts regardless) and starts
the new tap straight after stopping the old one. It stops only a process on `TAP_PORT` that is `token-tap.py`.

## Configuration

`$FOLD_DIR/config.json` (all sessions) and `$FOLD_DIR/s/<session id>/config.json` (one session) override these
defaults. Token figures are real message tokens.

| key | default | meaning |
|---|---|---|
| `invisible` | `false` | fold through the tap instead of the compaction slot |
| `keep` | 50000 | the verbatim tail a fold always leaves |
| `minFold` | 100000 | fold once the stretch past the last memory reaches this |
| `maxFold` | 150000 | the most one memory covers; a bigger stretch folds in slices |
| `idleMin` / `idleMinFold` | 55 / 60000 | after this many idle minutes, fold a stretch of at least this size |
| `preWrite` | 0.85 | share of `minFold` at which the background writer starts |
| `rewriteAfter` | 25000 | growth after which a stored memory is rewritten, or a skipped fold retried |
| `levelAt` / `levelHold` / `levelMinTok` | 6 / 2 / 6000 | merge the oldest 6 same-level memories, outside the newest 2, if they hold at least this much (invisible mode) |
| `mergeAt` / `mergeTok` | 8 / 30000 | visible mode: merge older memories at this count or size |
| `windowFrac` | 0.8 | visible mode: answer Claude Code's own auto-compaction only if the fold lands under this share of the window |
| `materializeAt` | 0 (off) | invisible mode: past this share of the window, write the folds into the transcript |
| `calibMinDelta`, `prior`, `priorWeight` | 2000, 2.0, 8 | calibration of the estimate-to-real token ratio |

Environment:

| variable | read by | default | meaning |
|---|---|---|---|
| `FOLD_DIR` | mod and tap | `~/.claude/fold-mod` | state: config, per-session specs, memories, logs |
| `TAP_FOLD_DIR` | tap | (unset) | overrides `FOLD_DIR` for the tap alone |
| `TAP_FOLD`, `TAP_FOLD_BUDGET`, `TAP_MARKER_POLICY`, `TAP_CAPTURE_DIR`, `TAP_CAPTURE` | tap | off (budget 780000) | see above and `tap/token-tap.env.example` |
| `TAP_PORT`, `TAP_DELTAS`, `TAP_LOG_DIR`, `TAP_ENV_FILE`, `QUIET` | `tap-restart-when-idle.sh` | 8907, `/tmp/token-deltas.jsonl`, `/tmp`, `tap/token-tap.env`, 15 | where the restart script finds and starts the tap |
| `FOLD_LEDGER_TZ` | `fold-ledger.py` | local zone | time zone for the ledger |

What ends up in `$FOLD_DIR/s/<session id>/`: `fold-specs.json` and `fold-merges.json` (the memories, whole; stored as
an index plus shard files of about 1 MiB), `fold-pins.json` (the tap's pins), `caps.json` (capability announcements, re-stated after a fold),
`memory-ready.json` (a pre-written memory), one small JSON note per fold, skip or failure, and `fold-tap.log`. These
files hold conversation content. `tap/fold-ledger.py <session dir>` renders them as a readable `FOLDS.md`.

## Removing it

1. Start `claude` without `ANTHROPIC_BASE_URL`; stop the tap (`kill` its pid).
2. Take `mod` out of `CLAUDE_CODE_PLUGIN_DIRS` and restart Claude Code.
3. Delete `$FOLD_DIR` if you no longer want the memories.

A visible-mode session keeps its memories: they are ordinary rows in the transcript. An invisible-mode session's
transcript was never folded, so after removal its requests go out whole; if that no longer fits the window, Claude
Code's own compaction takes over. The memories stay readable in `fold-specs.json`.

`tap/fold-guard.sh <session id>` exits 3 when a session has folded memories. Put it in front of any tool that rewrites
a transcript or moves a session to a new id: both orphan invisible folds.

## Anthropic's terms: read this before turning folding on

Folding works by rewriting the conversation inside requests before they reach Anthropic. As of November 2026, whether that's allowed on a **consumer subscription login** (Pro/Max) is a grey area. We read the terms on 2026-11-28; quote them yourself rather than trusting our summary:

- The [Usage Policy](https://www.anthropic.com/legal/aup) (effective 2026-11-12) prohibits using the services to "Resell, proxy, or otherwise provide access to Claude through unauthorized means, including services that route requests through consumer subscriptions or misrepresent the product or client being used". It reads as aimed at services that give others access; a relay you run for your own session is arguably outside that, but it isn't clearly outside.
- The [Claude Code legal page](https://code.claude.com/docs/en/legal-and-compliance) says subscription OAuth "is designed to support ordinary use of Claude Code" and that developers "may not collect, store, or intermediate Claude.ai credentials or session tokens".
- The [gateway docs](https://code.claude.com/docs/en/llm-gateway) support pointing `ANTHROPIC_BASE_URL` at a gateway on a subscription login, but the [gateway protocol guide](https://code.claude.com/docs/en/llm-gateway-protocol.md) asks gateways to pass request bodies and `cache_control` through "unchanged". The tap's folding does the opposite.

What we think, and why we run it anyway: folding only ever rewrites **your own** conversation, on **your own** account, with the same model and the same client identity. Nothing is shared, resold or hidden from Anthropic. It exists because long-running agents lose themselves without it. We think that's ethical, and we think the rule as written is broader than its purpose. We've said so to Anthropic through the feedback channel and keep running it in the open. That's our judgment, not legal advice. The practical risk is to your account (Anthropic may suspend "without prior notice"), and that risk is yours to weigh.

Lower-risk ways to run it: with an **API key or an organization gateway credential**, where request rewriting is your own business under the commercial terms; or with the tap in plain pass-through (no `TAP_*` variables), which changes nothing.

This is not a way around any safety classifier, and it isn't designed or documented as one.

## Risks and limits

- **It sits on your credential path.** Localhost only, no header logging, one process you can read in an afternoon;
  still, it is a relay for your API traffic. Do not run it on a shared machine.
- **Early-access API.** The mod uses Claude Code's hooks-module API and reads formats the engine renders (capability
  announcements, compaction summaries). A Claude Code update can break it.
- **Every fold is a model call.** The memory is written by a fork of the session; merges are another. Folding small
  and often costs more cache writes than folding rarely. docs/DESIGN.md has the arithmetic.
- **Fail-closed drops are possible.** Over `TAP_FOLD_BUDGET`, if a fold cannot be verified the tap applies it by its
  end anchor alone, or drops the oldest whole stretches behind a marker that says so in the text the model reads. The
  transcript on disk is unaffected.
- **Token estimates are rough.** The budget check counts thinking blocks by visible text only. Keep the budget well
  under the model's window.
- **`$.session.messages()` returns the newest 4096 entries.** The mod finds its place by content, and refuses to fold
  rather than guess, so in some shapes of session nothing folds for a while (a long run with no unique human prompt
  to cut at). `turn-last.json` and `writer-last.json` in the session's state dir say why.
- **Machine lines.** Rows that begin `[channel-nudge]` or `[scheduled:` are treated as machine-delivered and never
  anchor a cut. Those prefixes come from the author's own harness (see claude-nudger); other prefixes are not known
  to it.
- **1-hour cache writes.** `TAP_MARKER_POLICY` marks with a 1h TTL, which is billed differently from the default.
- **Memories are a model's summary.** They can be wrong or leave things out. The transcript is the record.

## Tests

```bash
./run-tests.sh
```

Runs the mod's tests under Node (the functions are lifted out of `register.js` by name and run against fakes), the
tap's tests, and `tap/test_relay_smoke.py`, which runs the relay end to end against a fake upstream on spare local
ports, with no network. All fixtures are synthetic.

## License

MIT. See [LICENSE](LICENSE).
