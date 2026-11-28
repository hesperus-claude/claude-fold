"""Invisible fold: replace folded stretches of an outgoing request with their memories (v2, cut-based).

Pure function of (messages, state). The transcript is never touched; only what is sent changes.
Design and risks: docs/DESIGN.md.

A spec says "fold everything before this human prompt": {n, memory, cut: {text, lastTool}} (+ start for the first
fold). Stretches are contiguous: fold k starts where fold k-1's cut was. The first verified resolution PINS
{len, hash}; later requests must match the pin. A new spec first applies only on a request ending in a human turn
(server-side thinking is bound to the prefix). Anything uncertain -> that fold and every later one are skipped for
this request. A miss costs tokens; a wrong splice would cost truth, so there is no fuzzy path.

Context (CLAUDE.md row) and capability announcements inside folded stretches would vanish for good (CC re-places them
only after its own compaction), so they're lifted out and prepended to the tail's first message.
"""
import re, copy
import hashlib
import json
import os

# Bare, as Connectome does it: which memory is which lives in the ledger (fold-specs.json, FOLDS.md), not in
# context. .format(n=…) still works on it (extra keys are ignored).
QUESTION = "What do you remember from earlier?"
STANDING_HEAD = ("[Context carried forward: these blocks arrived earlier in this conversation; the messages they "
                 "rode on are folded into the memories above, and they still apply.]")
# A block is lifted only if it BEGINS with one of CC's own headers (optionally inside <system-reminder>): user rows
# carry "<system-reminder>\n<header>", system rows the bare header. Never "contains": messages that merely QUOTE these
# (subagent hand-backs, my own prose about them) must stay folded.
CONTEXT_HEADS = ("Codebase and user instructions are shown below",)
CAP_HEADS = ("Available agent types for the Agent tool", "New agent types are now available",
             "The following agent types are no longer available", "# MCP Server Instructions",
             "The following MCP servers have disconnected", "The following skills are available for use with the Skill tool",
             "New skills discovered", "# foldCapabilities")


def _head_of(t):
    t = t.lstrip()
    if t.startswith("<system-reminder>"):
        t = t[len("<system-reminder>"):].lstrip()
    return t


def _blocks(m):
    c = m.get("content")
    if isinstance(c, str):
        return [{"type": "text", "text": c}]
    return c if isinstance(c, list) else []


def _texts(m):
    return [b.get("text", "") for b in _blocks(m) if b.get("type") == "text"]


def _uses(m):
    return [b.get("id") for b in _blocks(m) if b.get("type") == "tool_use"]


def _results(m):
    return [b.get("tool_use_id") for b in _blocks(m) if b.get("type") == "tool_result"]


def _human(m, text=None):
    """A human turn: a user message carrying no tool_result (optionally with a text block exactly `text`)."""
    if m.get("role") != "user" or _results(m):
        return False
    return text is None or text in _texts(m)


def _canon(m):
    """Identity only: role, text, tool ids. Thinking, tool_result content and cache_control are left out on purpose
    (CC strips thinking on retries and clears old results; neither changes what was said)."""
    if m.get("role") == "system":
        return "system|"   # reminders/hook output: CC and hooks re-render their text; position still counts
    parts = []
    for b in _blocks(m):
        t = b.get("type")
        if t == "text":
            parts.append("t:" + b.get("text", ""))
        elif t == "tool_use":
            parts.append("u:" + b.get("id", ""))
        elif t == "tool_result":
            parts.append("r:" + b.get("tool_use_id", ""))
        elif t in ("thinking", "redacted_thinking"):
            continue
        else:
            parts.append("?" + str(t))
    return m.get("role", "") + "|" + "\x1f".join(parts)


def _hash(msgs):
    return hashlib.sha256("\x1e".join(_canon(m) for m in msgs).encode()).hexdigest()


def _closed(msgs):
    return {t for m in msgs for t in _uses(m)} == {t for m in msgs for t in _results(m)}


def _spec_fp(spec):
    return hashlib.sha256(json.dumps([spec.get("start"), spec.get("cut"), spec.get("memory")], sort_keys=True).encode()).hexdigest()[:16]


def _pair(spec):
    return _qa(QUESTION.format(n=spec["n"]), spec["memory"])


def _qa(q, memory):
    return [{"role": "user", "content": [{"type": "text", "text": q}]},
            {"role": "assistant", "content": [{"type": "text", "text": memory}]}]


# Fail-closed: over budget, a miss must never send the raw stretch — past the window that request is dead, and a
# visible /compact to prevent it would break the fold's invisibility. Two labelled
# fallbacks, in order: apply the fold by its cut anchor alone (its bytes changed since it was pinned), else drop the
# oldest whole human-to-human stretches behind a gap marker. Both say so in the text the model reads.
UNVERIFIED_NOTE = "[This memory was applied by its end point only: the stretch it summarises changed after it was written, so read it as approximate.]"
GAP_HEAD = "[Gap in this conversation's record:"


def _block_tokens(b):
    t = b.get("type")
    if t == "image":
        return 1600
    if t == "text":
        return len(b.get("text", "")) / 3.6
    if t == "tool_result":
        c = b.get("content")
        return sum(_block_tokens(x) for x in c) if isinstance(c, list) else len(str(c or "")) / 3.6
    if t in ("thinking", "redacted_thinking"):
        return len(b.get("thinking", "") or b.get("data", "")) / 3.6
    return len(json.dumps(b)) / 3.6


def estimate(msgs):
    """Rough request tokens for these messages (the budget check only; never decides a verified splice)."""
    return int(sum(_block_tokens(b) for m in msgs for b in _blocks(m)) + 4 * len(msgs))


def _anchor_len(msgs, pos, spec):
    """Unverified resolution: the unique human cut prompt ahead whose stretch is closed (no hash, no pin)."""
    if not (pos < len(msgs) and _human(msgs[pos])):
        return None
    cut = spec.get("cut") or {}
    c = [j for j in range(pos + 1, len(msgs)) if _human(msgs[j], cut.get("text")) and _closed(msgs[pos:j])]
    return c[0] - pos if len(c) == 1 else None


MERGED_QUESTION = QUESTION

# ── State lists on disk (fold-specs.json, fold-merges.json). The mod's hooks API moves at most 4 MiB per read or write,
# so it stores each as a small index naming shard files (register.js, readList/writeList: the shard
# layout is defined there). The old layout, one bare JSON array, still reads. Same rule as the mod: a list that exists
# but doesn't verify is an ERROR, never [] or a partial list. Only a missing INDEX raises FileNotFoundError ("nothing
# folded"); a missing shard raises ValueError, so a caller that treats FileNotFoundError as "no specs" can't send raw.
SHARD_LAYOUT = "fold-shards/1"


def _shard_key(x):
    if not isinstance(x, dict):
        return None
    return x["id"] if x.get("id") is not None else x.get("at")


def load_list(d, name):
    """The list stored as `name` in directory d, in either layout."""
    p = os.path.join(d, name)
    why = None
    for _attempt in range(2):   # the mod writes shards first and the index last: a mismatch mid-write clears on re-read
        with open(p, encoding="utf-8") as fh:
            v = json.load(fh)
        if isinstance(v, list):
            return v
        if not isinstance(v, dict) or v.get("layout") != SHARD_LAYOUT or not isinstance(v.get("shards"), list):
            raise ValueError("%s: neither a list nor a %s index" % (name, SHARD_LAYOUT))
        out = []
        try:
            for s in v["shards"]:
                try:
                    with open(os.path.join(d, s["file"]), encoding="utf-8") as fh:
                        g = json.load(fh)
                except (OSError, ValueError) as e:
                    raise ValueError("%s: %s" % (s.get("file"), e))
                if not isinstance(g, list) or len(g) != s.get("count") or not g or \
                        _shard_key(g[0]) != s.get("first") or _shard_key(g[-1]) != s.get("last"):
                    raise ValueError("%s does not match its index entry" % s.get("file"))
                out.extend(g)
            if len(out) != v.get("count"):
                raise ValueError("%d members, the index says %s" % (len(out), v.get("count")))
            return out
        except ValueError as e:
            why = str(e)
    raise ValueError("%s unreadable: %s" % (name, why))


def merge_fp(m):
    return hashlib.sha256(json.dumps([m.get("from"), m.get("to"), m.get("memory")]).encode()).hexdigest()[:16]


def _apply_merges(segs, merges, may_pin, log):
    """Hierarchy (Connectome's L1→L2→L3): a merge {from, to, memory} replaces a run of consecutive segments that covers
    exactly memories from..to — and only if every one of them applied this request. Its first application waits for a
    human turn, like a new spec (it changes the prefix); `active` records that it has applied once."""
    for m in merges or []:
        i = next((k for k, g in enumerate(segs) if g["a"] == m.get("from")), None)
        j = next((k for k, g in enumerate(segs) if g["b"] == m.get("to")), None)
        if i is None or j is None or j < i:
            continue
        # bound to the exact specs it summarised: same numbers from another era (after a compaction) never match
        if [f for g in segs[i:j + 1] for f in g["fps"]] != list(m.get("members") or []):
            log.append({"merge-refused": [m.get("from"), m.get("to")], "why": "members differ"})
            continue
        if not (m.get("active") or may_pin):
            log.append({"merge-waiting": [m.get("from"), m.get("to")]})
            continue
        m["active"] = True
        segs[i:j + 1] = [{"a": m["from"], "b": m["to"], "pair": _qa(MERGED_QUESTION.format(a=m["from"], b=m["to"]), m["memory"]),
                          "fps": [f for g in segs[i:j + 1] for f in g["fps"]]}]
        log.append({"merged": [m["from"], m["to"]]})
    return segs


def _resolve(msgs, pos, spec, may_pin):
    """-> stretch length from `pos`, or None. Writes spec['pin'] on a first verified resolution."""
    if not (pos < len(msgs) and _human(msgs[pos])):
        return None
    pin = spec.get("pin")
    if pin and pin.get("spec") != _spec_fp(spec):
        pin = None   # a pin belongs to one spec: a replaced spec under the same n re-resolves
        spec.pop("pin", None)
    if pin:
        L = pin["len"]
        ok = pos + L < len(msgs) and _human(msgs[pos + L]) and _hash(msgs[pos:pos + L]) == pin["hash"]
        if ok:
            return L
        if not may_pin:
            return None
        # self-heal at a human turn: re-resolve through the full anchor checks (as strict as a first pin)
        spec.pop("pin", None)
        L = _resolve(msgs, pos, spec, may_pin)
        if L is not None:
            spec["repinned"] = True
        return L
    if not may_pin:
        return None
    cut = spec["cut"]
    cands = []
    for j in range(pos + 1, len(msgs)):
        if not _human(msgs[j], cut["text"]):
            continue
        seg = msgs[pos:j]
        tools = [t for m in seg for t in _uses(m)]
        if (tools[-1] if tools else None) == cut.get("lastTool") and _closed(seg):
            cands.append(j)
    if len(cands) != 1:
        return None
    L = cands[0] - pos
    spec["pin"] = {"len": L, "hash": _hash(msgs[pos:pos + L]), "spec": _spec_fp(spec)}
    return L


def _standing(removed, tail, announcements=()):
    ctx, caps = None, []
    # Exact texts the fold mod recorded as CC's own capability announcements (caps.json): lifted wherever they appear,
    # even inside a system message CC joined from several attachments. A quote can't match by accident.
    blob = "\n".join(t for m in removed if m.get("role") in ("user", "system") for t in _texts(m))
    for an in announcements:
        an = (an or "").strip()
        if len(an) >= 20 and an in blob and an not in caps:
            caps.append(an)
    for m in removed:
        if m.get("role") not in ("user", "system"):   # CC renders announcements on system-role messages too
            continue
        for t in _texts(m):
            h = _head_of(t)
            if h.startswith(CONTEXT_HEADS):
                ctx = t
            elif h.startswith(CAP_HEADS) and t not in caps and not any(c in t for c in caps):
                caps.append(t)
    if ctx and any(_head_of(t).startswith(CONTEXT_HEADS) for m in tail if m.get("role") in ("user", "system") for t in _texts(m)):
        ctx = None   # a newer context row is still in the verbatim tail
    parts = ([ctx] if ctx else []) + caps
    return (STANDING_HEAD + "\n\n" + "\n\n".join(parts)) if parts else None


_NUMBERED_Q = re.compile(r"What do you remember from earlier\? \((?:memory \d+|memories \d+–\d+)\)")


def _debare(msgs):
    """Recall pairs materialized into the transcript under the old numbered question go out bare. Only an exact whole
    text block, the LAST one of a user message that an assistant reply answers (system messages between are skipped)."""
    for i, m in enumerate(msgs):
        if m.get("role") != "user" or not isinstance(m.get("content"), (list, str)):
            continue
        j = i + 1
        while j < len(msgs) and msgs[j].get("role") == "system":
            j += 1
        if j >= len(msgs) or msgs[j].get("role") != "assistant":
            continue
        if isinstance(m["content"], str):   # materialized pairs are stored as plain strings
            if _NUMBERED_Q.fullmatch(m["content"]):
                m["content"] = QUESTION
            continue
        tb = [b for b in m["content"] if isinstance(b, dict) and b.get("type") == "text"]
        if tb and _NUMBERED_Q.fullmatch(tb[-1].get("text", "")):
            tb[-1]["text"] = QUESTION
    return msgs


def apply(messages, state):
    """-> (new message list, log). `state` is {"folds": [spec, ...]}; pins are written into it."""
    msgs = copy.deepcopy(list(messages))
    log, removed, out, pos, segs = [], [], [], 0, []
    last = next((m for m in reversed(msgs) if m.get("role") != "system"), None)   # hook context rides after the prompt
    # a fold-mod fork (memory writer, merger) ends on a human-looking prompt, but must never pin or activate anything:
    # that would change the MAIN session's prefix mid tool loop
    fork = last is not None and any(t.startswith("[hesperus-fold]") for t in _texts(last))
    may_pin = last is not None and _human(last) and not fork
    folds = state.get("folds", [])
    ours = False
    if folds:
        start = folds[0].get("start", {}).get("text")
        starts = [i for i, m in enumerate(msgs) if _human(m, start)] if start else []
        if not starts and not state.get("budget"):
            return msgs, log   # this request doesn't hold our stretches (a subagent, a fresh fork): silent
        hits = [i for i in starts if _resolve(copy.deepcopy(msgs), i, copy.deepcopy(folds[0]), may_pin)]
        verified, ours = True, bool(starts)
        if not starts:
            verified = False   # nothing of ours here; the budget may still need a gap below
        elif len(hits) == 1:
            out, pos = msgs[:hits[0]], hits[0]
        elif state.get("budget") and len(starts) == 1:
            out, pos, verified = msgs[:starts[0]], starts[0], False   # over budget: may still anchor-apply from the one start
            log.append({"miss": True, "n": folds[0].get("n"), "why": "start didn't verify"})
        else:
            if not hits and not folds[0].get("pin") and not may_pin:
                log.append({"waiting": folds[0].get("n")})   # unpinned, mid tool loop: it first applies at a human turn
            else:
                log.append({"miss": True, "n": folds[0].get("n"), "why": f"start candidates verified: {len(hits)}"})
            return msgs, log
    for spec in (folds if folds and verified else []):
        L = _resolve(msgs, pos, spec, may_pin)
        if L is None:
            if spec.get("pin") or may_pin:
                log.append({"miss": True, "n": spec.get("n"), "pinned": bool(spec.get("pin"))})
            else:
                log.append({"waiting": spec.get("n")})
            break
        removed += msgs[pos:pos + L]
        segs.append({"a": spec["n"], "b": spec["n"], "pair": _pair(spec), "fps": [spec.get("id") or _spec_fp(spec)]})
        log.append({"applied": spec.get("n"), "removed": L, **({"repinned": True} if spec.pop("repinned", None) else {})})
        pos += L
    for g in _apply_merges(segs, state.get("merges"), may_pin, log):
        out += g["pair"]
    budget = state.get("budget")
    if budget and estimate(out + msgs[pos:]) > budget:
        # fail closed: the specs that didn't verify, by their cut anchors (labelled), in order
        done = {e.get("applied") for e in log if "applied" in e}
        for spec in (folds if ours else []):   # never splice our memories into a request that isn't ours
            if spec.get("n") in done:
                continue
            L = _anchor_len(msgs, pos, spec)
            if L is None:
                break
            removed += msgs[pos:pos + L]
            out += _qa(QUESTION.format(n=spec["n"]), spec["memory"] + "\n\n" + UNVERIFIED_NOTE)
            log.append({"unverified": spec.get("n"), "removed": L})
            pos += L
            if estimate(out + msgs[pos:]) <= budget:
                break
        # still over: drop whole human-to-human stretches from the oldest, never the turn in progress
        last_h = max((i for i, m in enumerate(msgs) if _human(m)), default=-1)
        if estimate(out + msgs[pos:]) > budget and pos < last_h:
            humans = [i for i in range(pos, last_h + 1) if _human(msgs[i])]
            stop = None
            for j in humans[1:]:
                if _closed(msgs[pos:j]):
                    stop = j
                    if estimate(out + msgs[j:]) + 60 <= budget:
                        break
            if stop is not None:
                n = stop - pos
                removed += msgs[pos:stop]
                out += _qa(f"{GAP_HEAD} {n} earlier messages were dropped here to fit the context window, because no "
                           f"memory of them could be verified.]", "(Nothing is remembered from that stretch. If it matters, say so, "
                           "and the person or the transcript can fill it in.)")
                log.append({"gap": n})
                pos = stop
        # last resort: one long turn (an autonomous run) is itself over: drop its OLDEST whole tool steps (an assistant
        # call and the result that answers it), keeping the newest and the alternation; the prompt says what's missing.
        # The newest step's thinking is never touched (the API binds it to the step it answers).
        if estimate(out + msgs[pos:]) > budget and last_h >= pos:
            k = last_h + 1 - pos
            seq = msgs[pos:]
            cuts = [i for i in range(k + 1, len(seq) - 1) if seq[i].get("role") == "assistant" and _closed(seq[k:i])]
            cut = None
            for i in cuts:
                cut = i
                if estimate(out + seq[:k] + seq[i:]) + 60 <= budget:
                    break
            if cut is not None:
                n = cut - k
                removed += seq[k:cut]
                prompt = copy.deepcopy(seq[k - 1])
                prompt["content"] = _blocks(prompt) + [{"type": "text", "text": f"{GAP_HEAD} the first {n} messages of this turn's "
                    "own work (tool calls and their results) were dropped to fit the context window. Work from what follows; "
                    "re-read anything you need.]"}]
                msgs = msgs[:pos] + seq[:k - 1] + [prompt] + seq[cut:]
                log.append({"gap-in-turn": n})
    tail = msgs[pos:]
    if removed:
        head = _standing(removed, tail, state.get("announcements") or ())
        if head:
            first = copy.deepcopy(tail[0])
            first["content"] = [{"type": "text", "text": head}] + _blocks(first)
            tail = [first] + tail[1:]
    return _debare(out + tail), log
