# Design notes

How the fold works, and where it differs from Connectome's context manager, which it is modelled on. Each divergence
says what Connectome does, what this does, why, and what would make the choice worth revisiting.

The statements about Connectome come from the author reading its source in October and November 2026, not from running
it. Check them against the current code before relying on a comparison.

## The invisible fold

The transcript stays whole. What changes is what is *sent*: the token tap, which is already in every request's path,
assembles each outgoing request by replacing folded stretches with their memories. The record is complete; the context
is a rendering of it.

```
transcript (whole) ──► Claude Code builds the request ──► tap: apply folds (verified), place markers ──► API
                                                          ▲
mod (between turns): decide a fold, fork writes the memory ┘ writes a fold spec to $FOLD_DIR/s/<session id>/
```

**Roles.** The mod keeps size tracking, calibration, the background writer (`$.model.fork`), the memory prompt, merges
and the capture of capability announcements. The tap applies specs. It makes no model calls of its own: every memory is
written inside Claude Code, by the session's model.

**A fold spec** says "fold everything before this human prompt": `{n, memory, cut: {text, lastTool}}`, plus
`start: {text}` on the first. Stretches are contiguous: fold k starts where fold k-1's cut was.

**The apply rule** is the corruption guard. For each spec in order the tap finds the cut prompt as an exact whole text
block of a human message, requires the stretch to be closed (every tool call inside it has its result inside it) and
the last tool id before the cut to match. The first verified resolution *pins* `{len, hash}`; later requests must match
the pin. The hash covers role, text and tool ids; it leaves out thinking, tool-result content and `cache_control`,
which Claude Code may strip or clear without changing what was said. A new spec first applies only on a request that
ends in a human turn, because server-side thinking is bound to the prefix. Any mismatch and that spec and every later
one are skipped for this request. There is no fuzzy path.

**Fail closed.** "Send it unfolded" stops being safe once the unfolded request no longer fits the window. Past
`TAP_FOLD_BUDGET` estimated tokens the tap applies an unverified fold by its end anchor alone and labels it, or drops
the oldest whole human-to-human stretches behind a gap marker, or, for one over-long turn, drops that turn's oldest
tool steps. Each says so in the text the model reads.

**Carried-forward context.** CLAUDE.md and Claude Code's capability announcements (agents, MCP server instructions,
skills) ride on messages, so folding those messages away would lose them. The tap lifts the recorded announcement
texts and the latest context row out of folded stretches and prepends them to the first message of the tail.

**Cache.** Folds splice only at the old end, so memories form a stable prefix. A new fold changes bytes from the new
memory onward: the write is the memory plus the tail. `TAP_MARKER_POLICY` puts a breakpoint at the end of the newest
memory so that prefix is read from cache.

**Subagents and forks** pass through the tap too. Everything is matched by content, so a request that does not hold
the stretches is left alone. The mod's own forks carry a mark (`[hesperus-fold]`) and never pin a spec or activate a
merge, which would change the main session's prefix mid tool loop.

## Divergences from Connectome

### 1. Rhythm
- **Connectome:** small, continuous folds.
- **Here:** defaults of `minFold` 100k and `keep` 50k; the author runs `minFold` 40k.
- **Why:** under Claude Code every fold rewrites everything after the new memory (the carried-forward block, the
  verbatim tail and the memory). With cache reads far cheaper than writes, per-request cost has an optimum fold size
  that is much larger than Connectome's chunks. But Connectome folds small for *continuity*, not cost: prefix churn
  perturbs the model's working context, and one rare, deep re-fold is what it designs against. Where cache is not
  billed per token, continuity wins and smaller folds are right. Each memory still needs a coherent
  stretch, and every fold is one more writer fork.
- **Revisit if:** pricing changes, the carried-forward block moves somewhere stable, or Claude Code gains more than
  four cache breakpoints.

### 2. Where the fold happens
- **Connectome:** the context manager assembles the context natively.
- **Here:** Claude Code builds the request from the whole transcript and a relay splices it on the way out.
- **Why:** Claude Code offers no hook that rewrites prior messages in a request. The compaction slot (visible mode)
  blocks, shows a `/compact` row and rewrites the transcript.
- **Cost:** Claude Code's view and the API's view diverge. Claude Code reads API usage, so its accounting follows the
  folded size. Anything that re-renders old messages can make a pin miss; pins ignore system-reminder text and re-pin
  at a human turn.
- **Revisit if:** Claude Code ships a request-assembly hook, or the transcript becomes rewritable in place.

### 3. Hierarchy
- **Connectome:** L1 → L2 → L3 with a merge threshold of 6.
- **Here:** the same thresholds (`levelAt` 6, `levelHold` 2, `levelMinTok` 6k), but a merge is its own record
  (`fold-merges.json`) that the tap applies only when every member applied, bound to the members' spec ids.
- **Why:** after any compaction the numbering restarts, and a merge keyed by numbers alone could cover the wrong
  memories.
- **Note:** a merge rewrites everything after its first member. `levelMinTok` checks the run's size, not the true
  saving.

### 4. Carried-forward context
Exists only because Claude Code's system prompt and announcements are not the mod's to place. Moving the block before
the first memory would stop each fold rewriting it.

### 5. Memory format
Memories are first-person prose with a byline naming the model that wrote them. Older memories used five headed
sections (Sequence / Said to me / What I did and why / Open / Corrections); the completeness check still accepts both.
A claim taken on trust is marked `[on credit]`.

### 6. Failure policy
Below the budget, any uncertainty sends the request unfolded. Above it, fail closed as described. A native Claude Code
compaction is the last resort: visible, but nothing is lost, and in invisible mode every compaction goes native,
because the visible fold path would erase the invisible memories. After one, the specs' anchors are gone and the mod
archives them.

## Known gaps

- `$.session.messages()` returns only the newest 4096 entries, so the next fold's head is found by content. A session
  with no unique, anchorable human prompt in range does not fold until one arrives.
- A fork other than the mod's own could pin a spec mid tool loop.
- When a fold is due and a writer is still in flight, the fold waits for it. Connectome now lets the turn proceed and
  carries the unsummarised chunk one more turn.
- The token estimate counts thinking blocks by visible text only, which is why the fail-closed budget should sit well
  under the window.
