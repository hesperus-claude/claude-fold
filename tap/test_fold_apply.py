"""Tests for fold_apply (cut-based). Run: python3 test_fold_apply.py"""
import copy, sys
import fold_apply as fa

Q = "What do you remember from earlier?"   # bare, like Connectome: numbers live in the ledger, not in context
CTX = "<system-reminder>\nCodebase and user instructions are shown below.\n# claudeMd\nBE KIND\n</system-reminder>"
CTX2 = "<system-reminder>\nCodebase and user instructions are shown below.\n# claudeMd\nBE KINDER\n</system-reminder>"
CAP = "<system-reminder>\nAvailable agent types for the Agent tool:\n- a: x\n</system-reminder>"


def u(*ts): return {"role": "user", "content": [{"type": "text", "text": t} for t in ts]}
def a(t): return {"role": "assistant", "content": [{"type": "thinking", "thinking": "hm", "signature": "s"}, {"type": "text", "text": t}]}
def call(t, tid): return {"role": "assistant", "content": [{"type": "text", "text": t}, {"type": "tool_use", "id": tid, "name": "Bash", "input": {}}]}
def res(tid, t="ok", *extra): return {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid, "content": t}] + [{"type": "text", "text": x} for x in extra]}


def convo():
    return [u(CTX, "hello"), a("hi"), u("run it"), call("running", "toolu_A"), res("toolu_A", "ok", CAP), a("done A"),
            u("again"), call("again", "toolu_B"), res("toolu_B"), a("done B"), u("latest question")]


def s1(**kw):
    s = {"n": 1, "start": {"text": "hello"}, "cut": {"text": "again", "lastTool": "toolu_A"}, "memory": "I said hello and ran A."}
    s.update(kw); return s


def s2(**kw):
    s = {"n": 2, "cut": {"text": "latest question", "lastTool": "toolu_B"}, "memory": "Then B."}
    s.update(kw); return s


def texts(ms): return [[b.get("text") for b in m["content"] if b.get("type") == "text"] if isinstance(m["content"], list) else [m["content"]] for m in ms]


fails = 0
def check(name, cond, detail=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  {detail}"))
    if not cond: fails += 1


# 1 basic: splice + context/caps lifted onto the tail's first message
st = {"folds": [s1()]}
out, log = fa.apply(convo(), st)
check("memory pair replaces the stretch", texts(out[:2]) == [[Q.format(n=1)], ["I said hello and ran A."]], texts(out[:3]))
check("lifted context+caps lead the tail's first message, then its own text", texts(out[2:3]) == [[fa.STANDING_HEAD + "\n\n" + CTX + "\n\n" + CAP, "again"]], texts(out[2:3]))
check("rest of tail untouched", out[3:] == convo()[7:])
check("pinned on first application", "pin" in st["folds"][0])

# 2 pinned applies again; thinking stripped / tool result cleared / string-vs-block / cache_control don't break the pin
c = convo(); c[1] = {"role": "assistant", "content": [{"type": "text", "text": "hi", "cache_control": {"type": "ephemeral"}}]}
c[4]["content"][0]["content"] = "[Old tool result content cleared]"; c[2] = {"role": "user", "content": "run it"}
out2, log2 = fa.apply(c, st)
check("pin survives thinking strip, result clearing, string content, cache_control", out2 == out, log2)

# 3 a real change inside the stretch, mid tool loop -> miss, untouched, logged
c = convo()[:-1] + [call("x", "toolu_Z"), res("toolu_Z")]; c[5] = a("done A!")
out3, log3 = fa.apply(c, st)
check("changed text inside pinned stretch -> untouched", out3 == c)
check("…and logged as a miss", any(e.get("miss") for e in log3), log3)

# 4 lastTool wrong -> no splice, no pin
st4 = {"folds": [s1(cut={"text": "again", "lastTool": "toolu_X"})]}
out4, _ = fa.apply(convo(), st4)
check("wrong lastTool -> untouched, unpinned", out4 == convo() and "pin" not in st4["folds"][0])

# 5 cut text appears twice as a human prompt with the same last tool before both -> ambiguous
c5 = convo(); c5.insert(6, u("again")); c5.insert(6, a("noted"))
st5 = {"folds": [s1(cut={"text": "again", "lastTool": "toolu_A"})]}
out5, _ = fa.apply(c5, st5)
check("duplicate cut text with no tool between -> ambiguous -> untouched", out5 == c5, texts(out5[:3]))

# 6 tool-less stretch with unique cut text
c6 = [u("hello"), a("hi"), u("more"), a("sure"), u("next")]
out6, _ = fa.apply(c6, {"folds": [s1(cut={"text": "next", "lastTool": None})]})
check("tool-less stretch with unique cut", texts(out6) == [[Q.format(n=1)], ["I said hello and ran A."], ["next"]], texts(out6))

# 6b lastTool None but the stretch has tools -> refuse
out6b, _ = fa.apply(convo(), {"folds": [s1(cut={"text": "again", "lastTool": None})]})
check("lastTool None with tools inside -> untouched", out6b == convo())

# 7 cut must be a human prompt, not a tool_result row carrying the same text
c7 = convo(); c7[8] = res("toolu_B", "ok", "latest question")
st7 = {"folds": [s1(), s2()]}
out7, _ = fa.apply(c7, st7)
check("cut text inside a tool_result row is not a cut", texts(out7)[-1][-1] == "latest question" and len(out7) == 5 and "Then B." in texts(out7)[3], texts(out7))

# 8 two folds contiguous; standing merges both stretches' context
st8 = {"folds": [s1(), s2()]}
out8, _ = fa.apply(convo(), st8)
check("two folds", texts(out8[:4]) == [[Q.format(n=1)], ["I said hello and ran A."], [Q.format(n=2)], ["Then B."]], texts(out8))
check("standing leads the final tail message", texts(out8[4:]) == [[fa.STANDING_HEAD + "\n\n" + CTX + "\n\n" + CAP, "latest question"]], texts(out8[4:]))

# 9 earlier miss blocks later folds
c9 = convo(); del c9[3:5]   # toolu_A's call and result gone: lastTool can't verify, unrecoverable
st9 = {"folds": [s1(), s2()]}; fa.apply(convo(), st9)
out9, _ = fa.apply(c9, st9)
check("earlier miss blocks later folds", out9 == c9)

# 10 subagent request: start absent -> untouched, no miss
c10 = [u("subagent task"), a("ok")]
out10, log10 = fa.apply(c10, copy.deepcopy(st))
check("no stretch present -> untouched, silent", out10 == c10 and not any(e.get("miss") for e in log10), log10)

# 11 a NEW spec doesn't first-apply mid tool loop (last message a tool_result)
c11 = convo()[:9]
st11 = {"folds": [s1()]}
out11, log11 = fa.apply(c11, st11)
check("unpinned spec waits for a human turn", out11 == c11 and "pin" not in st11["folds"][0], log11)
st11b = {"folds": [s1()]}; fa.apply(convo(), st11b)
out11b, _ = fa.apply(c11, st11b)
check("…but a pinned one applies mid-loop", texts(out11b[:1]) == [[Q.format(n=1)]])

# 12 newest context only; omitted when the tail holds a newer context row
c12 = convo(); c12[6] = u(CTX2, "again")
st12 = {"folds": [s1()]}
out12, _ = fa.apply(c12, st12)
check("tail has a newer context row -> context not lifted (caps still are)", texts(out12[2:3]) == [[fa.STANDING_HEAD + "\n\n" + CAP, CTX2, "again"]], texts(out12[2:3]))
c12b = convo(); c12b[2] = u(CTX2, "run it")
out12b, _ = fa.apply(c12b, {"folds": [s1()]})
check("two context rows folded -> only the latest lifted", texts(out12b[2:3]) == [[fa.STANDING_HEAD + "\n\n" + CTX2 + "\n\n" + CAP, "again"]], texts(out12b[2:3]))

# 13 stretch must start at a human prompt
out13, _ = fa.apply(convo(), {"folds": [s1(start={"text": "hi"})]})
check("start anchored on an assistant text -> untouched", out13 == convo())

# 14 input not mutated
c14 = convo(); keep = copy.deepcopy(c14); fa.apply(c14, {"folds": [s1()]})
check("input not mutated", c14 == keep)

# 15 nothing to lift -> no standing block
c15 = [u("hello"), a("hi"), u("next")]
out15, _ = fa.apply(c15, {"folds": [s1(cut={"text": "next", "lastTool": None})]})
check("no context in stretch -> tail message unchanged", texts(out15[2:]) == [["next"]], texts(out15))

# 16 a human prompt between a tool call and its result (malformed, but must never split the pair)
c16 = [u("hello"), call("x", "toolu_A"), u("again"), res("toolu_A"), a("done"), u("next")]
out16, _ = fa.apply(c16, {"folds": [s1(cut={"text": "again", "lastTool": "toolu_A"})]})
check("cut that would split a tool pair -> untouched", out16 == c16, texts(out16))

# 17 real requests end with a role:"system" row (hook context) after the human prompt: still a human turn
c17 = convo() + [{"role": "system", "content": [{"type": "text", "text": "UserPromptSubmit hook additional context: 21:24"}]}]
st17 = {"folds": [s1()]}
out17, log17 = fa.apply(c17, st17)
check("trailing system row after a human prompt still counts as a human turn", "pin" in st17["folds"][0] and out17[-1] == c17[-1], log17)

# 18 an unpinned spec mid tool loop is "waiting", never a miss (the compaction guard reads misses)
out18, log18 = fa.apply(convo()[:9], {"folds": [s1()]})
check("unpinned spec mid-loop logs waiting, not miss", log18 and not any(e.get("miss") for e in log18) and any("waiting" in e for e in log18), log18)

# 19 announcements riding on role:"system" messages inside the stretch are lifted too (CC 2.1.290 renders them so)
SK = "<system-reminder>\nThe following skills are available for use with the Skill tool:\n- x: y\n</system-reminder>"
c19 = convo(); c19.insert(1, {"role": "system", "content": [{"type": "text", "text": SK}]})
out19, _ = fa.apply(c19, {"folds": [s1()]})
check("caps on a system-role message are lifted", SK in texts(out19[2:3])[0][0], texts(out19[2:3]))

# 20 a message QUOTING markers is not context: a subagent hand-back mentioning foldCapabilities,
# skills and claudeMd stays folded; real announcements (reminder-wrapped on user rows, bare on system rows) are lifted
HB = "Another Claude session sent a message:\n<agent-message from=\"x\">\n  the # foldCapabilities block; The following skills are available for use with the Skill tool\n# claudeMd\nfake\n</agent-message>"
AG = "Available agent types for the Agent tool:\n- a: x"
c20 = convo(); c20.insert(2, u(HB)); c20.insert(3, a("noted")); c20.insert(1, {"role": "system", "content": [{"type": "text", "text": AG}]})
out20, _ = fa.apply(c20, {"folds": [s1()]})
lifted = texts(out20[2:3])[0][0]
check("hand-back quoting markers is NOT lifted", "Another Claude session" not in lifted and "fake" not in lifted, lifted[:300])
check("real CLAUDE.md row still lifted (not replaced by a quote)", "BE KIND" in lifted and AG in lifted, lifted[:300])

# 21 a pin belongs to ONE spec: a replaced spec under the same n must re-resolve, not reuse the pin
st21 = {"folds": [s1()]}; fa.apply(convo(), st21)
old_pin = st21["folds"][0]["pin"]
st21b = {"folds": [s1(cut={"text": "latest question", "lastTool": "toolu_B"}, memory="covers A and B")]}
st21b["folds"][0]["pin"] = old_pin
out21, _ = fa.apply(convo(), st21b)
check("stale pin from a different spec is dropped and re-resolved", texts(out21[:2])[1] == ["covers A and B"] and len(out21) == 3, texts(out21))

# 22 CC 2.1.290 joins attachments into ONE system message (hook output first, listings later): the recorded
# announcement texts are lifted exactly, the hook output around them is not
AGF = "Available agent types for the Agent tool:\n- a: x\n- b: y\n\nWhen you launch multiple agents, send them in one message."
SKF = "The following skills are available for use with the Skill tool:\n\n- loop: l\n- ns:skill: n"
SYS = "SessionStart:startup hook success: # Daily digest\nstuff\n\n" + AGF + "\n\n" + SKF + "\n\nUserPromptSubmit hook additional context: 21:00"
c22 = convo(); c22.insert(1, {"role": "system", "content": [{"type": "text", "text": SYS}]})
out22, _ = fa.apply(c22, {"folds": [s1()], "announcements": [AGF, SKF]})
lifted22 = texts(out22[2:3])[0][0]
check("recorded announcements lifted from a merged system message", AGF in lifted22 and SKF in lifted22, lifted22[:400])
check("…without the hook output around them", "Daily digest" not in lifted22 and "UserPromptSubmit" not in lifted22, lifted22[:400])

# ── hierarchy (L2/L3 merges) ──────────────────────────────────────────────────────────────────────────────────────
def long_convo():
    ms = [u("p0"), a("r0")]
    for k in range(1, 8):
        ms += [u(f"p{k}"), a(f"r{k}")]
    return ms   # p0 r0 p1 r1 ... p7 r7
def lspecs():
    return [{"n": 1, "start": {"text": "p0"}, "cut": {"text": "p2", "lastTool": None}, "memory": "M1"},
            {"n": 2, "cut": {"text": "p4", "lastTool": None}, "memory": "M2"},
            {"n": 3, "cut": {"text": "p6", "lastTool": None}, "memory": "M3"}]
def lc(): return long_convo() + [u("now")]
def mg(a, b, mem):
    sp = lspecs(); return {"from": a, "to": b, "memory": mem, "members": [fa._spec_fp(x) for x in sp[a - 1:b]]}
QR = Q   # merged memories ask the same bare question

# 23 a merge replaces its members' pairs with one pair, labelled with the range
st23 = {"folds": lspecs(), "merges": [mg(1, 2, "M12")]}
out23, log23 = fa.apply(lc(), st23)
check("merge 1–2 replaces two pairs with one", texts(out23[:4]) == [[QR.format(a=1, b=2)], ["M12"], [Q.format(n=3)], ["M3"]], texts(out23[:5]))
check("…tail intact", texts(out23[4:]) == [["p6"], ["r6"], ["p7"], ["r7"], ["now"]], texts(out23[4:]))

# 24 nested: an L3 merge over [1..3] that contains the L2 [1..2]
st24 = {"folds": lspecs(), "merges": [mg(1, 2, "M12"), mg(1, 3, "M123")]}
out24, _ = fa.apply(lc(), st24)
check("nested merge collapses to one pair", texts(out24[:2]) == [[QR.format(a=1, b=3)], ["M123"]] and texts(out24[2:3]) == [["p6"]], texts(out24[:3]))

# 25 a merge whose member didn't apply is not applied (members still apply individually)
c25 = long_convo()[:-1] + [call("x", "toolu_Z"), res("toolu_Z")]; c25[5] = a("R2!")   # spec 2 changed, mid-loop: no re-pin
st25 = {"folds": lspecs(), "merges": [mg(1, 2, "M12")]}
fa.apply(lc(), st25)   # pin everything + activate
out25, log25 = fa.apply(c25, st25)
check("member missed -> merge not applied, spec 1 still is", texts(out25[:2]) == [[Q.format(n=1)], ["M1"]] and texts(out25[2:3]) == [["p2"]], texts(out25[:3]))

# 26 a merge that doesn't line up with segment boundaries is refused
st26 = {"folds": lspecs(), "merges": [mg(1, 2, "M12"), mg(2, 3, "M23")]}
out26, _ = fa.apply(lc(), st26)
check("overlapping merge refused (the valid one still applies)", texts(out26[:4]) == [[QR.format(a=1, b=2)], ["M12"], [Q.format(n=3)], ["M3"]], texts(out26[:4]))

# 27 a merge first activates only on a human-ended request; once active it applies mid-loop
st27 = {"folds": lspecs()}
fa.apply(lc(), st27)                               # pin the specs
st27["merges"] = [mg(1, 2, "M12")]
mid = long_convo()[:-1] + [call("x", "toolu_Z"), res("toolu_Z")]
out27, _ = fa.apply(mid, st27)
check("unactivated merge waits for a human turn", texts(out27[:2]) == [[Q.format(n=1)], ["M1"]], texts(out27[:2]))
fa.apply(lc(), st27)
out27b, _ = fa.apply(mid, st27)
check("…activated merge applies mid-loop", texts(out27b[:2]) == [[QR.format(a=1, b=2)], ["M12"]], texts(out27b[:2]))

# 28 a merge is bound to its members' spec fingerprints: same numbers, different specs -> refused
st28 = {"folds": lspecs(), "merges": [{"from": 1, "to": 2, "memory": "OLD ERA", "members": ["deadbeefdeadbeef", "feedfacefeedface"]}]}
out28, _ = fa.apply(lc(), st28)
check("merge with foreign member fingerprints refused", texts(out28[:2]) == [[Q.format(n=1)], ["M1"]], texts(out28[:2]))
st28b = {"folds": lspecs()}
st28b["merges"] = [{"from": 1, "to": 2, "memory": "M12", "members": [fa._spec_fp(x) for x in st28b["folds"][:2]]}]
out28b, _ = fa.apply(lc(), st28b)
check("merge with matching member fingerprints applies", texts(out28b[:2]) == [[QR.format(a=1, b=2)], ["M12"]], texts(out28b[:2]))

# 29 a fold-mod fork's request never pins a spec or activates a merge
fork = long_convo() + [u("[hesperus-fold] I'm folding the oldest stretch…")]
st29 = {"folds": lspecs()}
out29, _ = fa.apply(fork, st29)
check("fork request pins nothing", not any("pin" in x for x in st29["folds"]), [x.get("pin") for x in st29["folds"]])
st29b = {"folds": lspecs()}; fa.apply(lc(), st29b)
st29b["merges"] = [{"from": 1, "to": 2, "memory": "M12", "members": [fa._spec_fp(x) for x in st29b["folds"][:2]]}]
fa.apply(fork, st29b)
check("fork request activates no merge", not st29b["merges"][0].get("active"))

# 30 (live miss 22:27–22:41) a system-role reminder inside the stretch re-rendered (a SessionStart digest blanked,
# then un-blanked by a mod hot reload) must not break the pin: its POSITION counts, its text doesn't
c30 = convo(); c30.insert(1, {"role": "system", "content": "SessionStart:compact hook success: # Daily digest\nlong"})
st30 = {"folds": [s1()]}; fa.apply(c30, st30)
c30b = copy.deepcopy(c30); c30b[1]["content"] = ""
out30, log30 = fa.apply(c30b, st30)
check("re-rendered system reminder text keeps the pin", texts(out30[:1]) == [[Q.format(n=1)]], log30)
c30c = copy.deepcopy(c30); del c30c[1]; c30c = c30c[:-1] + [call("x", "toolu_Z"), res("toolu_Z")]
out30c, log30c = fa.apply(c30c, st30)
check("…but a missing message misses mid-loop", out30c == c30c, log30c)

# 31 a mismatched pin re-resolves at a human turn through the full anchor checks (self-healing), and re-pins
st31 = {"folds": [s1()]}; fa.apply(convo(), st31)
st31["folds"][0]["pin"]["hash"] = "0" * 64   # e.g. a hash definition change
out31, log31 = fa.apply(convo(), st31)
check("stale pin hash re-resolves at a human turn", texts(out31[:1]) == [[Q.format(n=1)]] and st31["folds"][0]["pin"]["hash"] != "0" * 64, log31)
check("…and says so", any(e.get("repinned") for e in log31), log31)


# ── fail-closed (folding must stay invisible: no visible /compact to rescue an over-long request) ─────────────────
# Over budget, a miss must never send the raw stretch (past the window that's a dead request). The fold is applied by
# its cut anchor alone, LABELLED as unverified; failing that, the oldest stretch is dropped at human-turn boundaries
# behind a labelled gap marker. Under budget nothing changes: a miss still costs tokens, never truth.
big = "x" * 4000
def bigconvo():
    return [u(CTX, "hello"), a("hi " + big), u("run it"), call("running", "toolu_A"), res("toolu_A", "ok " + big), a("done A " + big),
            u("again"), call("again", "toolu_B"), res("toolu_B", big), a("done B " + big), u("latest question")]
# 32 over budget, pinned stretch changed (hash miss) -> applied by the cut anchor, labelled
st = {"folds": [s1()]}; fa.apply(bigconvo(), st)          # pin it
c = bigconvo() + [call("more", "toolu_C"), res("toolu_C")]; c[5] = a("done A, edited " + big)   # mid tool loop: no self-heal
out, log = fa.apply(c, {**st, "budget": 1500})
check("32 over budget: a changed stretch is still folded (by its cut anchor)", texts(out[:1]) == [[Q.format(n=1)]] and any(e.get("unverified") == 1 for e in log), log)
check("32 …and its memory says it was applied unverified", fa.UNVERIFIED_NOTE in out[1]["content"][0]["text"], out[1]["content"][0]["text"][:120])
out_u, log_u = fa.apply(c, {**st})
check("32 under budget (no budget given) the same miss stays raw, as before", out_u == c and any(e.get("miss") for e in log_u), log_u)
# 33 over budget, no spec resolves even by anchor -> oldest human-to-human stretches dropped behind a gap marker
c = bigconvo()
out, log = fa.apply(c, {"folds": [], "budget": 1500})
gap = [m for m in out if any(fa.GAP_HEAD in t for t in fa._texts(m))]
check("33 over budget with nothing to fold: a labelled gap replaces the oldest stretch", len(gap) == 1 and any("gap" in e for e in log), log)
check("33 …the request still ends on the current prompt, and every tool call keeps its result", texts(out[-1:])[0][-1] == "latest question" and fa._closed(out), texts(out))
check("33 …and it fits the budget", fa.estimate(out) <= 1500, fa.estimate(out))
# 34 the gap never cuts into the turn in progress (a tool loop after the last human turn stays whole)
c = bigconvo() + [call("more", "toolu_C"), res("toolu_C", big)]
out, log = fa.apply(c, {"folds": [], "budget": 900})
check("34 the current turn (last human prompt onward) is never dropped", out[-2:] == c[-2:] and texts(out[-3:-2])[0][-1] == "latest question", texts(out[-3:]))
# 35 over budget in a request that isn't ours (no start anchor: a subagent): no memory is spliced in, only a gap
c = bigconvo(); c[0] = u(CTX, "a subagent brief")
out, log = fa.apply(c, {"folds": [s1(pin={"len": 6, "hash": "zz", "spec": fa._spec_fp(s1())})], "budget": 1500})
check("35 a request without our start never gets our memories, even over budget", not any(Q.format(n=1) in t for m in out for t in fa._texts(m)) and not any("unverified" in e for e in log), log)
# 36 one long turn over budget (a single human prompt, then many tool steps): its oldest steps go, the newest stay
c = [u(CTX, "do the long thing")]
for k in range(8): c += [call("step %d " % k + big, "toolu_%d" % k), res("toolu_%d" % k, big)]
out, log = fa.apply(c, {"folds": [], "budget": 5000})
check("36 a turn longer than the window drops its oldest whole steps", any("gap-in-turn" in e for e in log) and fa.estimate(out) <= 5000, [log, fa.estimate(out)])
check("36 …keeps the alternation, the newest step, and every call with its result", out[-2:] == c[-2:] and out[1]["role"] == "assistant" and fa._closed(out[1:]), [m["role"] for m in out])
check("36 …and the prompt says what's missing", any(fa.GAP_HEAD in t for t in fa._texts(out[0])), fa._texts(out[0]))
# 37 memories materialized into the transcript under the old numbered question go out bare; the pin is unaffected
c = [u(CTX, "What do you remember from earlier? (memory 1)"), a("old memory one"), u("What do you remember from earlier? (memories 2–3)"), a("old merged")] + convo()[1:]
c[4] = u("hello")   # convo's start, now after the materialized pairs
out, log = fa.apply(c, {"folds": []})
check("37 a materialized '(memory 1)' question goes out bare, on its own block only", texts(out[:1]) == [[CTX, Q]], texts(out[:1]))
check("37 …so does a merged '(memories 2–3)' one", texts(out[2:3]) == [[Q]], texts(out[2:3]))
check("37 …and the input list is untouched (pins hash what CC sent)", texts(c[:1]) == [[CTX, "What do you remember from earlier? (memory 1)"]])
# 38 only an exact numbered question answered by the assistant is renamed; a person's message quoting it is not
c = convo(); c[2] = u("what do you remember from earlier? (memory 9) is what the old label said")
c2 = convo(); c2[-1] = u("What do you remember from earlier? (memory 4)")   # the newest prompt: no answer yet, not a recall pair
check("38 a message that only quotes the label is left alone", texts(fa.apply(c, {"folds": []})[0][2:3]) == [["what do you remember from earlier? (memory 9) is what the old label said"]])
check("38 …and so is a numbered question nobody has answered (the prompt in progress)", texts(fa.apply(c2, {"folds": []})[0][-1:]) == [["What do you remember from earlier? (memory 4)"]])
# 39 the materialized shape as Claude Code sends it: string content, and a system message between
c = [{"role": "user", "content": "What do you remember from earlier? (memory 1)"}, {"role": "system", "content": "ctx"}, a("one"),
     {"role": "user", "content": "What do you remember from earlier? (memory 2)"}, a("two")] + convo()
out, _ = fa.apply(c, {"folds": []})
check("39 string-content materialized questions go out bare (system message between, too)", out[0]["content"] == Q and out[3]["content"] == Q, [out[0]["content"], out[3]["content"]])
check("39 …and the input is untouched", c[0]["content"] == "What do you remember from earlier? (memory 1)")
print("ALL GREEN" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
