# The tap's side-lane test: which requests are NOT the live reply (a live-text consumer must drop them).
# Run: python3 test_token_tap_side_lane.py
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location("tap", __file__.replace("test_token_tap_side_lane.py", "token-tap.py"))
tap = importlib.util.module_from_spec(spec); spec.loader.exec_module(tap)
def body(*user_texts):
    msgs = []
    for t in user_texts: msgs += [{"role": "user", "content": [{"type": "text", "text": t}]}, {"role": "assistant", "content": [{"type": "text", "text": "ok"}]}]
    return json.dumps({"model": "claude-opus-5-5", "messages": msgs[:-1]}).encode()
def blocks(first, last_texts):
    msgs = [{"role": "user", "content": [{"type": "text", "text": first}]}, {"role": "assistant", "content": [{"type": "text", "text": "ok"}]},
            {"role": "user", "content": [{"type": "text", "text": t} for t in last_texts]}]
    return json.dumps({"model": "claude-opus-5-5", "messages": msgs}).encode()
_tail = lambda b: json.dumps({**json.loads(b), "messages": json.loads(b)["messages"] + [{"role": "assistant", "content": [{"type": "text", "text": "ok"}]}]}).encode()
cases = [
    ("the fold writer, request ending on an assistant row", _tail(body("hi", "[hesperus-fold] write the memory")), True),
    ("a real turn ending on an assistant row", _tail(body("hi", "what did the paper say?")), False),
    ("a real turn", body("hi", "what did the paper say?"), False),
    ("the suggestion engine", body("hi", "[SUGGESTION MODE: predict the user's next message]"), True),
    ("the fold writer", body("hi", "[hesperus-fold] write the memory"), True),
    ("CC compaction (full)", body("hi", "Your task is to create a detailed summary of the conversation so far, paying close attention..."), True),
    ("CC compaction (partial)", body("hi", "Your task is to create a detailed summary of this conversation. This summary will be placed at the start..."), True),
    ("the phrase quoted EARLIER, a real last turn", body("Your task is to create a detailed summary of X", "thanks, now the other bug"), False),
    # a fold-writer lane must not reach a live-text consumer because its mark sits behind a big reminder block
    ("the fold writer behind a big reminder block (> 4000 bytes)", blocks("hi", ["<system-reminder>\n" + "x" * 9000 + "\n</system-reminder>", "[hesperus-fold] write the memory"]), True),
    ("the fold writer whose prompt quotes a '\"role\"' string", body("hi", '[hesperus-fold] write the memory\n- «the request\'s \"role\": \"user\" line»'), True),
    ("a real turn whose text QUOTES the writer's mark mid-text", body("hi", "the tap missed '[hesperus-fold]' this afternoon"), False),
    ("a real turn after a big reminder block", blocks("hi", ["<system-reminder>\n" + "x" * 9000 + "\n</system-reminder>", "how is the gate going?"]), False),
    ("the recall question with an en dash (memories 3–5), behind a reminder", blocks("hi", ["<system-reminder>\n" + "x" * 9000 + "\n</system-reminder>", "What do you remember from earlier? (memories 3–5)"]), True),
    ("a body that isn't JSON (the old byte scan still decides)", b'garbage "role": "user", "text": "[hesperus-fold] write"', True),
]
fails = 0
for name, b, want in cases:
    got = tap.is_side_lane(b); ok = got == want; fails += not ok
    print(("✓" if ok else "✗"), name, "→", got)
print(f"{len(cases) - fails} passed, {fails} failed"); sys.exit(1 if fails else 0)
