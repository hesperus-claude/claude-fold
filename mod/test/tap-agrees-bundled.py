"""The tap's side of bundled-prompt-cut.cjs: what the planner stores as cut.text, the tap (fold_apply.apply) resolves at the
right row and nowhere else. Run: python3 -I test/tap-agrees-bundled.py <dir holding fold_apply.py>
The tap matches a cut anchor as an EXACT whole text block of a human message (`text in _texts(m)`): no prefix, no substring,
no strip. So the planner's anchor for a bundled row must be the row's whole block — which is what anchorFor returns."""
import copy, json, os, sys
sys.path.insert(0, sys.argv[1])
import fold_apply as fa

here = os.path.dirname(os.path.abspath(__file__))
T = {k: v["text"] for k, v in json.load(open(os.path.join(here, "fixtures", "bundled-rows-1126.json"), encoding="utf-8"))["rows"].items()}
HUMAN = "Good morning! Pinging to help you fold ;)"
twin = T["bareNudge2"] + "\n" + HUMAN   # the same human text behind a different nudge


def human(t): return {"role": "user", "content": [{"type": "text", "text": t}]}
def use(i): return {"role": "assistant", "content": [{"type": "tool_use", "id": i, "name": "Bash", "input": {}}]}
def result(i): return {"role": "user", "content": [{"type": "tool_result", "tool_use_id": i, "content": "ok"}]}
def say(t): return {"role": "assistant", "content": [{"type": "text", "text": t}]}


# 0 head | t1 | 3 bundled (nudge lines, then the operator's prompt) | t2 | 6 twin | 7 reply | 8 a later BARE copy of twin's nudge line, no tool between | 9 reply | 10 now
msgs = [human("Anything else"), use("t1"), result("t1"), human(T["goodMorning"]), use("t2"), result("t2"),
        human(twin), say("ok"), human(T["bareNudge2"]), say("ok"), human("A real prompt")]
res = []


def check(name, got, want):
    res.append(got == want)
    print("PASS" if got == want else "FAIL", name, "got", got, "want", want)


def first_fold(cut_text, last_tool):
    spec = {"n": 2, "memory": "m", "start": {"text": "Anything else"}, "cut": {"text": cut_text, "lastTool": last_tool}}
    _, log = fa.apply(copy.deepcopy(msgs), {"folds": [spec]})
    return next((e.get("removed") for e in log if "applied" in e), None), log


check("the planner's anchor for the bundled row (its whole text) folds exactly rows 0..2", first_fold(T["goodMorning"], "t1")[0], 3)
check("the twin (same human text, other nudge) folds exactly to ITS row", first_fold(twin, "t2")[0], 6)
check("the human words alone are no anchor to the tap (no substring match): the fold misses, nothing is spliced", first_fold(HUMAN, "t1")[0], None)
check("…and no prefix match either (the row's first 200 chars)", first_fold(T["goodMorning"][:200], "t1")[0], None)
# the hazard anchorFor's whole-or-nothing guard closes: a bare nudge line as a cut anchor. Its recurrence at row 8 has the
# same last tool before it as row 6 would (t2), so the tap would cut at row 8: the wrong place, two rows late.
check("HAZARD (why a bundled row never anchors on a nudge-line block): a bare nudge anchor lands on the later recurrence",
      first_fold(T["bareNudge2"], "t2")[0], 8)
print("[tap-agrees-bundled] %d passed, %d failed" % (sum(res), len(res) - sum(res)))
sys.exit(0 if all(res) else 1)
