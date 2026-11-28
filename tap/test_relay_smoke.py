"""End-to-end smoke test of the relay, with no network: a fake upstream on one spare local port, the tap on another.
Run: python3 test_relay_smoke.py
Checks: (1) with no TAP_* set the request body arrives upstream byte for byte and the response comes back whole, with
the text deltas teed; (2) the credential header is forwarded and appears in no file the tap writes; (3) with TAP_FOLD a
fold spec is spliced into the outgoing request; (4) with TAP_MARKER_POLICY the cache_control breakpoints are re-placed.
"""
import importlib.util, json, os, socket, sys, tempfile, threading, time, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
tmp = tempfile.mkdtemp(prefix="tapsmoke-")
for k in [k for k in os.environ if k.startswith("TAP_")] + ["FOLD_DIR"]:
    os.environ.pop(k, None)
os.environ["TAP_FOLD_DIR"] = os.path.join(tmp, "fold")
sys.path.insert(0, HERE)
spec = importlib.util.spec_from_file_location("tap", os.path.join(HERE, "token-tap.py"))
tap = importlib.util.module_from_spec(spec); spec.loader.exec_module(tap)

SECRET = "sk-test-not-a-real-credential"
seen = []   # (path, headers, body) as the fake upstream received them
SSE = b"".join(b"event: x\ndata: " + json.dumps(e).encode() + b"\n\n" for e in [
    {"type": "message_start", "message": {"model": "test-model", "usage": {"input_tokens": 3}}},
    {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hello"}},
    {"type": "content_block_delta", "delta": {"type": "text_delta", "text": ", world"}},
    {"type": "message_delta", "delta": {"stop_reason": "end_turn"}},
    {"type": "message_stop"}])


class Upstream(BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        seen.append((self.path, dict(self.headers), self.rfile.read(n)))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(SSE)))
        self.end_headers()
        self.wfile.write(SSE)

    do_DELETE = do_PUT = do_PATCH = do_POST

    def log_message(self, *a):
        pass


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


up = ThreadingHTTPServer(("127.0.0.1", free_port()), Upstream)
threading.Thread(target=up.serve_forever, daemon=True).start()
tap.UPSTREAM = "http://127.0.0.1:%d" % up.server_address[1]
deltas = os.path.join(tmp, "deltas.jsonl")
tee = tap.Tee(deltas)
srv = ThreadingHTTPServer(("127.0.0.1", free_port()), tap.make_handler(tap.httpx.Client(http2=False, timeout=30.0), tee, False))
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = "http://127.0.0.1:%d/v1/messages" % srv.server_address[1]
fails = []


def check(name, ok, d=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else "  " + str(d)[:300]))
    if not ok:
        fails.append(name)


def post(body):
    r = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json", "Authorization": "Bearer " + SECRET})
    with urllib.request.urlopen(r, timeout=30) as f:
        return f.status, f.read()


# 1. pass-through
sid = "12345678-1234-1234-1234-123456789abc"
u = lambda t: {"role": "user", "content": [{"type": "text", "text": t}]}
a = lambda t: {"role": "assistant", "content": [{"type": "text", "text": t}]}
pad = "x" * 120000   # the marker policy and the capture only act on main-call bodies over 100 KB
msgs = [u("first prompt"), a("reply one " + pad), u("second prompt"), a("reply two " + pad), u("third prompt"), a("reply three " + pad), u("now")]
plain = json.dumps({"model": "test-model", "max_tokens": 10, "stream": True, "metadata": {"user_id": json.dumps({"session_id": sid})},
                    "system": [{"type": "text", "text": "You are a test."}], "tools": [{"name": "t", "input_schema": {}}], "messages": msgs}).encode()
status, back = post(plain)
check("the tap listens on 127.0.0.1 only", srv.server_address[0] == "127.0.0.1")
check("no TAP_* set: the request body reaches upstream byte for byte", seen and seen[-1][2] == plain, len(seen))
check("…the response comes back whole", status == 200 and back == SSE, (status, len(back)))
check("…and the credential header is forwarded as sent", seen[-1][1].get("Authorization") == "Bearer " + SECRET)
time.sleep(0.2)
recs = [json.loads(l) for l in open(deltas)]
check("the text deltas are teed in order, with a lane id and an end record",
      "".join(r["text"] for r in recs if "text" in r) == "Hello, world" and recs[-1].get("end") and all("req" in r for r in recs), recs)
check("the tee file is mode 0600", (os.stat(deltas).st_mode & 0o777) == 0o600, oct(os.stat(deltas).st_mode))

# 1b. every method Claude Code may use is relayed (the Files API deletes), not answered 501 by the tap itself
for method in ("DELETE", "PUT", "PATCH"):
    r = urllib.request.Request(URL.replace("/messages", "/files/file_x"), data=b"{}", method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=30) as f:
            code = f.status
    except urllib.error.HTTPError as e:
        code = e.code
    check("a %s request is relayed upstream" % method, code == 200 and seen[-1][0] == "/v1/files/file_x", code)

# 1c. the tee never writes through a symlink (the default path is in /tmp, where another account could plant one)
victim = os.path.join(tmp, "victim.txt")
os.symlink(victim, os.path.join(tmp, "planted.jsonl"))
t2 = tap.Tee(os.path.join(tmp, "planted.jsonl")); t2.text("assistant text", None); t2.text("more", None)
check("the tee does not follow a symlink at its path", not os.path.exists(victim))
os.unlink(os.path.join(tmp, "planted.jsonl"))

# 3. fold: one spec covering everything before "third prompt"
d = os.path.join(tmp, "fold", "s", sid); os.makedirs(d)
json.dump([{"id": "spec-1", "n": 1, "memory": "I remember the first two exchanges.", "start": {"text": "first prompt"},
            "cut": {"text": "third prompt", "lastTool": None}}], open(os.path.join(d, "fold-specs.json"), "w"))
os.environ["TAP_FOLD"] = "1"
post(plain)
sent = json.loads(seen[-1][2])
texts = [b["text"] for m in sent["messages"] for b in (m["content"] if isinstance(m["content"], list) else [])]
check("TAP_FOLD: the folded stretch is replaced by its recall pair", texts[:3] == ["What do you remember from earlier?", "I remember the first two exchanges.", "third prompt"], texts[:4])
check("…the tail after the cut is verbatim", sent["messages"][2:] == msgs[4:], len(sent["messages"]))
check("…and the tap pinned the spec in its own file", os.path.exists(os.path.join(d, "fold-pins.json")))
check("…Content-Length matches the rewritten body", int(seen[-1][1]["Content-Length"]) == len(seen[-1][2]))
os.environ["TAP_FOLD_BUDGET"] = ""   # set but empty (a commented-out value in an env file): the default, not a raw request
post(plain)
check("…an empty TAP_FOLD_BUDGET still folds", b"I remember the first two exchanges." in seen[-1][2] and b"reply one" not in seen[-1][2])
del os.environ["TAP_FOLD_BUDGET"]

# 4. marker policy on top of the fold
os.environ["TAP_MARKER_POLICY"] = "1"
os.environ["TAP_CAPTURE_DIR"] = os.path.join(tmp, "cap")
post(plain)
sent = json.loads(seen[-1][2])
marked = lambda blk: blk.get("cache_control") == {"type": "ephemeral", "ttl": "1h"}
n_marks = seen[-1][2].count(b'"cache_control"')
check("TAP_MARKER_POLICY: the conversation end is marked", marked(sent["messages"][-1]["content"][-1]))
check("…the end of the newest memory is marked", marked(sent["messages"][1]["content"][-1]))
check("…the last tool schema and the last system block are marked", marked(sent["tools"][-1]) and marked(sent["system"][-1]))
check("…four breakpoints, no more", n_marks == 4, n_marks)

# 2. the credential is in no file the tap wrote (tee, fold state, captures)
leaks = []
for root, _, files in os.walk(tmp):
    for f in files:
        if SECRET.encode() in open(os.path.join(root, f), "rb").read():
            leaks.append(f)
caps = sorted(os.listdir(os.path.join(tmp, "cap")))
check("TAP_CAPTURE_DIR: a body and a header file were kept", any(f.startswith("req-") for f in caps) and any(f.startswith("hdr-") for f in caps), caps)
check("the credential appears in no file the tap wrote", not leaks, leaks)

srv.shutdown(); up.shutdown()
print("ALL GREEN" if not fails else "FAILED: %d" % len(fails))
sys.exit(1 if fails else 0)
