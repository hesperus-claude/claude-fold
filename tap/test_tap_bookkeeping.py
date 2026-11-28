"""A failed pin or log write must not unsplice the request . Usage: python3 test_tap_bookkeeping.py [token-tap.py]"""
import importlib.util, json, os, sys, tempfile
path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "token-tap.py")
tmp = tempfile.mkdtemp(prefix="taptest-")
os.environ["TAP_FOLD_DIR"] = tmp
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("tap", path); tap = importlib.util.module_from_spec(spec); spec.loader.exec_module(tap)
sid = "12345678-1234-1234-1234-123456789abc"
d = os.path.join(tmp, "s", sid); os.makedirs(d)
json.dump([{"n": 1, "memory": "m", "cut": {"text": "x"}}], open(os.path.join(d, "fold-specs.json"), "w"))
def fake_apply(msgs, cfg):
    for sp in cfg["folds"]:
        sp["pin"] = {"len": 1}   # a new pin -> the tap must write fold-pins.json
    return msgs[:1], [{"applied": 1, "removed": len(msgs) - 1}]
tap.fold_apply.apply = fake_apply
req = {"metadata": {"user_id": json.dumps({"session_id": sid})}, "messages": [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}, {"role": "user", "content": "c"}]}
ok = True
for name, broken in [("pin write fails", "replace"), ("log write fails", "log")]:
    real_replace, real_open = os.replace, open
    if broken == "replace":
        tap.os.replace = lambda *a: (_ for _ in ()).throw(PermissionError("held by another process"))
    else:
        import builtins
        def bad_open(f, *a, **k):
            if str(f).endswith("fold-tap.log"): raise PermissionError("held")
            return real_open(f, *a, **k)
        tap.open = bad_open
    out = json.loads(tap._fold_body(json.dumps(req).encode(), {}))
    good = len(out["messages"]) == 1
    ok &= good
    print("PASS" if good else "FAIL", name, "-> request has", len(out["messages"]), "messages (want 1, spliced)")
    tap.os.replace = real_replace
    if hasattr(tap, "open") and tap.open is not real_open: del tap.open
sys.exit(0 if ok else 1)
