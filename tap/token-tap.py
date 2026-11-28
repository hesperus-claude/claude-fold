#!/usr/bin/env python3
"""token-tap — a local relay between Claude Code and the Anthropic API.

WHAT THIS IS
    A relay you point Claude Code at with ANTHROPIC_BASE_URL=http://127.0.0.1:<port>. Requests go on to
    api.anthropic.com; a COPY of the assistant's text deltas is written to a file or fifo, so something else (a live
    caption, a remote view of the session) can read tokens as they arrive instead of after the turn ends.

WHAT IT CHANGES
    With no TAP_* variable set: nothing. Request headers are forwarded as they came (hop-by-hop headers aside), the
    request body is untouched, and the response body is forwarded byte for byte, in order. The tee parses a separate
    copy. Each of these is opt-in by one environment variable and reversible by unsetting it and restarting the tap:
      TAP_FOLD=1           rewrite the outgoing `messages`: stretches the fold mod has folded are replaced by their
                           memories (fold_apply.py). Any doubt about a splice sends that stretch unfolded.
      TAP_FOLD_BUDGET=N    with TAP_FOLD: past N estimated message tokens, fail closed (apply a fold by its end anchor,
                           or drop the oldest stretches behind a labelled gap) rather than send a request too long.
      TAP_MARKER_POLICY=1  re-place the request's cache_control breakpoints (see the handler). Metadata only.
      TAP_CAPTURE_DIR=dir  keep the last 8 forwarded main-call bodies (each is the ENTIRE conversation) and their
                           headers with auth values redacted, mode 0600. An instrument; leave it off unless needed.
      TAP_CAPTURE=path     keep the last forwarded body in one file, mode 0600.

IT DOES NOT BUFFER
    `iter_raw()` yields whatever the socket has now; each chunk is forwarded before it is parsed. A relay that waited
    for a complete response would serialise the whole turn.

SECURITY, PLAINLY
    Your API credential passes through this process, and it sees your traffic only because you set
    ANTHROPIC_BASE_URL deliberately. It binds 127.0.0.1 only and never logs headers; the tee holds assistant text and
    per-request timing and usage numbers, mode 0600. Do not run it on a shared machine and do not point anyone else's
    client at it. Whether rewriting your own requests this way fits the terms your account runs under is yours to check.

USAGE
    python3 token-tap.py [--port 8907] [--out /tmp/token-deltas.jsonl] [--presence NAME] [--fifo] [--verbose]
    ANTHROPIC_BASE_URL=http://127.0.0.1:8907 claude

    Consumers read --out as JSON lines, one lane per request ("req"):
      {"t": <s since the request was sent>, "text": "...", "req": N}   /   {"end": true, "req": N}
    --presence NAME labels the default output path (/tmp/token-deltas-NAME.jsonl): one tap per stream, one port per tap.
"""
import argparse
import json
import os
import re
import stat
import zlib
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import sys as _sys
_sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fold_apply

# The fold mod's state dir. The mod reads FOLD_DIR too (mod/hooks/register.js): the two must agree.
FOLD_DIR = os.environ.get("TAP_FOLD_DIR") or os.environ.get("FOLD_DIR") or os.path.expanduser("~/.claude/fold-mod")
_FOLD_LOCK = threading.Lock()
_LAST_SPECS = {}
_LAST_MERGES = {}


def _tap_err(msg):
    try:
        with open(os.path.join(FOLD_DIR, "fold-tap-errors.log"), "a") as fh:
            fh.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


def _fold_body(body, headers):
    """Specs come from the fold mod (s/<sid>/fold-specs.json); pins are the tap's own (fold-pins.json), so the two
    writers never share a file. Status per request that holds our stretches -> fold-tap.json (+ fold-tap.log)."""
    if not body or body.lstrip()[:1] not in (b"{", "{"):
        return body   # bodyless probes (a health check's GET /v1/models) aren't requests to fold
    try:
        req = json.loads(body)
        sid = json.loads((req.get("metadata") or {}).get("user_id") or "{}").get("session_id")
        if not sid or not re.fullmatch(r"[0-9a-f-]{36}", sid):
            return body
        d = os.path.join(FOLD_DIR, "s", sid)
        try:
            specs = fold_apply.load_list(d, "fold-specs.json")   # either layout: one array, or the sharded index
            _LAST_SPECS[sid] = specs
        except FileNotFoundError:
            if not os.path.isdir(d):
                return body   # not a fold-mod session at all
            specs = []         # a fold session with nothing folded (yet, or just materialized): the budget still holds
        except Exception:
            specs = _LAST_SPECS.get(sid)   # the mod's write isn't atomic: a half-written file must not unfold us
            if specs is None:
                return body
        budget = int(os.environ.get("TAP_FOLD_BUDGET") or "780000")   # set-but-empty is the default, not an error
        if not specs and fold_apply.estimate(req.get("messages") or []) <= budget:
            return body   # nothing folded yet, and it fits
        specs = specs or []
        with _FOLD_LOCK:
            pf = os.path.join(d, "fold-pins.json")
            try:
                pins = json.load(open(pf))
            except Exception:
                pins = {}
            for sp in specs:   # pins keyed by spec fingerprint, not n: two specs sharing an n can't trade pins
                k = fold_apply._spec_fp(sp)
                if k in pins:
                    sp["pin"] = pins[k]
            try:
                merges = fold_apply.load_list(d, "fold-merges.json")
                _LAST_MERGES[sid] = merges
            except FileNotFoundError:
                merges = []
            except Exception:
                merges = _LAST_MERGES.get(sid, [])
            for mg in merges:
                if pins.get("m:" + fold_apply.merge_fp(mg)):
                    mg["active"] = True
            try:
                ann = [x.get("text") for x in json.load(open(os.path.join(d, "caps.json")))]
            except Exception:
                ann = []
            # fail closed past this many message tokens (the window less system+tools+output headroom): over it, a miss
            # anchor-applies (labelled) or gaps instead of sending raw, which past the window is a dead request
            new, log = fold_apply.apply(req.get("messages") or [], {"folds": specs, "merges": merges, "announcements": ann, "budget": budget})
            fresh = {fold_apply._spec_fp(sp): sp["pin"] for sp in specs if sp.get("pin")}
            fresh.update({"m:" + fold_apply.merge_fp(mg): 1 for mg in merges if mg.get("active")})
            # bookkeeping never decides the body: a failed pin or log write must not land in the outer except and send
            # the request RAW (test_tap_bookkeeping.py)
            if fresh != pins:
                try:
                    tmp = pf + ".tmp"
                    with open(tmp, "w") as fh:
                        json.dump(fresh, fh)
                    os.replace(tmp, pf)
                except Exception as e:
                    _tap_err("pin write: %r" % (e,))
            if log:
                try:
                    lastu = next((m for m in reversed(req.get("messages") or []) if m.get("role") == "user"), None)
                    isfork = bool(lastu) and any(t.startswith("[hesperus-fold]") for t in fold_apply._texts(lastu))
                    rec = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "in": len(req.get("messages") or []), "out": len(new), "log": log, "fork": isfork}
                    with open(os.path.join(d, "fold-tap.json"), "w") as fh:
                        json.dump(rec, fh)
                    lp = os.path.join(d, "fold-tap.log")
                    # rotate at 2 MB: the fold mod reads this file whole for its last 40 lines
                    if os.path.exists(lp) and os.path.getsize(lp) > 2 * 1024 * 1024:
                        os.replace(lp, lp + ".1")
                    with open(lp, "a") as fh:
                        fh.write(json.dumps(rec) + "\n")
                except Exception as e:
                    _tap_err("log write: %r" % (e,))
        if any(k in e for e in log for k in ("applied", "merged", "unverified", "gap", "gap-in-turn")):
            req["messages"] = new
            body = json.dumps(req).encode()   # ASCII escapes: a lone surrogate can't raise
            headers["Content-Length"] = str(len(body))
        return body
    except Exception as e:
        try:
            with open(os.path.join(FOLD_DIR, "fold-tap-errors.log"), "a") as fh:
                fh.write("%s %r\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), e))
        except Exception:
            pass
        return body

import httpx

UPSTREAM = "https://api.anthropic.com"
# Headers that describe THIS connection rather than the request, and must not be relayed.
HOP_BY_HOP = {"host", "content-length", "connection", "keep-alive", "transfer-encoding",
              "upgrade", "proxy-authorization", "proxy-authenticate", "te", "trailers"}



# A side lane: the session model replaying the whole conversation for something that is NOT the live reply, so no
# live-text consumer (a remote view, a voice) may show or speak it. Only the request's LAST message tells them apart:
#   - the suggestion engine ("[SUGGESTION MODE:"): it predicts USER text; read aloud it impersonates the person;
#   - the fold mod's memory writer ("[hesperus-fold]") and its recall question;
#   - Claude Code's compaction ("Your task is to create a detailed summary of").
SIDE_LANE_MARKS = (re.compile(rb'\[SUGGESTION MODE:'), re.compile(rb'"text"\s*:\s*"\[hesperus-fold\]'),
                   # the writer asks a bare question (mod/hooks/register.js, Q); anchored to the START of a
                   # text field so a tool result that merely quotes the question never hides a real reply
                   re.compile(rb'"text"\s*:\s*"What do you remember from earlier\?(?: \((?:memory \d+|memories \d+\xe2\x80\x93\d+)\))?"'),
                   re.compile(rb'Your task is to create a detailed summary of'))
def _last_message_texts(body: bytes):
    """The text blocks of the request's LAST message, or None if the body isn't the JSON we expect."""
    # the last USER message, as the fold path finds a fork's prompt: a writer's request need not END on its prompt
    try:
        msgs = json.loads(body).get("messages")
        c = next(m for m in reversed(msgs) if m.get("role") == "user").get("content")
    except Exception:
        return None
    if isinstance(c, str):
        return [c]
    return [b.get("text", "") for b in (c or []) if isinstance(b, dict) and b.get("type") == "text"]

def is_side_lane(body: bytes) -> bool:
    # Read the last message itself, not a byte window after the last '"role"': Claude Code puts reminder blocks (many
    # KB) in front of a fork's prompt, which pushes the mark past any fixed window.
    texts = _last_message_texts(body)
    if texts is None:
        lm = body.rfind(b'"role"')
        return lm > 0 and any(m.search(body[lm:lm + 4000]) for m in SIDE_LANE_MARKS)
    # each mark is matched as it would be in the JSON (its anchors include the '"text": "' prefix)
    return any(m.search(b'"text": ' + json.dumps(t, ensure_ascii=False).encode()) for t in texts for m in SIDE_LANE_MARKS)

class Tee:
    """Where copied deltas go. Append-only, line-delimited, flushed per write."""

    def __init__(self, path, fifo=False):
        self.path = path
        self.t0 = None
        self.t_first_byte = None
        self.t_first_text = None
        self.usage = None
        self.count = 0
        self.lock = threading.Lock()
        if fifo and not os.path.exists(path):
            os.mkfifo(path, 0o600)

    # RETENTION. This is a TRANSPORT BUFFER, not a transcript: a consumer reads each line once and never seeks back,
    # and the real transcript already exists in ~/.claude/projects. So the ceiling is small: 1 MB, one generation
    # kept. The short tail stays (rather than truncating to zero) so a lossy relay can be diagnosed by diffing what
    # it received against what it emitted.
    MAX_BYTES = 1024 * 1024

    def _roll_if_big(self):
        try:
            if stat.S_ISFIFO(os.stat(self.path).st_mode):
                return                                    # a fifo has no size and must NOT be
                                                          # replaced — os.replace would destroy the
                                                          # pipe out from under its reader
            if os.path.getsize(self.path) < self.MAX_BYTES:
                return
            os.replace(self.path, self.path + ".1")      # atomic; readers keep the old inode
        except OSError:
            pass                                          # missing or racing — never fatal

    def _emit(self, rec):
        # A dead or absent consumer must NEVER break the conversation: drop silently. A fifo with no reader would
        # BLOCK on open (holding the lock, freezing the relay mid-turn); O_NONBLOCK turns that into ENXIO.
        try:
            with self.lock:
                line = (json.dumps(rec, ensure_ascii=False) + "\n").encode()
                try:
                    is_fifo = stat.S_ISFIFO(os.stat(self.path).st_mode)
                except OSError:
                    is_fifo = False
                if is_fifo:
                    fd = os.open(self.path, os.O_WRONLY | os.O_NONBLOCK)
                    try:
                        os.write(fd, line)
                    finally:
                        os.close(fd)
                else:
                    # 0600: the tee is assistant text, and the default path is in /tmp. O_NOFOLLOW: in a shared
                    # directory someone else can plant a symlink at the path; never write through one.
                    with os.fdopen(os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600), "ab") as fh:
                        fh.write(line)
                        fh.flush()
                self.count += 1                           # under the lock: was racy outside it
                if self.count % 500 == 0:                 # cheap: stat once per 500 deltas
                    self._roll_if_big()
        except Exception:
            pass

    # TIMING. The origin is the moment the request is handed upstream, so every t is wall-clock from "asked":
    #   t_send  : request handed to upstream        (set by the handler)
    #   t_first : first byte of any SSE event back  -> network + queue + prefill
    #   t_text  : first text delta                  -> + first token generated  == time to first token
    # Timing lives in a Turn, created per request: this is a ThreadingHTTPServer and Claude Code fires more than one
    # request per turn, so shared timing state would race.
    # LANES. Claude Code also sends sidecar generations (spinner status, suggestion prediction) through the same
    # relay. Every record carries "req", a process-unique lane id, and the ttft record carries "model", so a consumer
    # can group and filter lanes instead of splicing a sidecar into live prose.
    _req_seq = __import__("itertools").count(1)

    class Turn:
        __slots__ = ("t0", "t_first_byte", "t_first_text", "usage", "req", "model",
                     "has_tools", "max_tokens", "is_ghost", "stop_reason", "ev")

        def __init__(self, t_send, req):
            self.t0 = t_send
            self.t_first_byte = None
            self.t_first_text = None
            self.usage = None
            self.req = req
            self.model = None
            self.has_tools = None      # request declared a tools array
            self.max_tokens = None     # request's max_tokens (probes ask tiny)
            self.is_ghost = None       # suggestion-engine probe (predicts USER text)
            self.stop_reason = None    # message_delta's stop_reason — tool_use means
                                       # the harness turn CONTINUES past this lane
            self.ev = {}               # raw SSE event-type counts per request, emitted in the end record

    def start_turn(self, t_send):
        """Returns a Turn. The caller owns it; the Tee no longer holds turn state."""
        return Tee.Turn(t_send, next(Tee._req_seq))

    @staticmethod
    def mark_first_byte(turn):
        if turn is not None and turn.t_first_byte is None:
            turn.t_first_byte = time.time()

    @staticmethod
    def note_usage(turn, usage, model=None):
        """Token accounting + model id from `message_start`. Cache hits are the main TTFT
        lever; the model id is what lets a consumer tell the main lane from a sidecar."""
        if turn is not None and isinstance(usage, dict):
            turn.usage = usage
        if turn is not None and model:
            turn.model = model

    def text(self, s, turn=None):
        now = time.time()
        t0 = turn.t0 if turn else now
        if turn is not None and turn.t_first_text is None:
            turn.t_first_text = now
            rec = {"t": round(now - t0, 3), "event": "ttft", "req": turn.req}
            if turn.model:
                rec["model"] = turn.model
            if turn.has_tools is not None:
                rec["tools"] = turn.has_tools
            if turn.max_tokens is not None:
                rec["max_tokens"] = turn.max_tokens
            if turn.is_ghost:
                rec["ghost"] = True
            if turn.t_first_byte:
                rec["t_first_byte"] = round(turn.t_first_byte - t0, 3)
            if turn.usage:
                u = turn.usage
                for k_out, k_in in (("in", "input_tokens"), ("out", "output_tokens"),
                                    ("cache_read", "cache_read_input_tokens"),
                                    ("cache_write", "cache_creation_input_tokens")):
                    if k_in in u:
                        rec[k_out] = u[k_in]
            self._emit(rec)
        rec = {"t": round(now - t0, 3), "text": s}
        if turn is not None:
            rec["req"] = turn.req
        self._emit(rec)

    def end(self, turn=None):
        if turn is not None:
            rec = {"t": round(time.time() - turn.t0, 3), "end": True, "req": turn.req}
            if turn.stop_reason:
                rec["stop"] = turn.stop_reason   # tool_use = turn continues; end_turn = done
            if turn.ev:
                rec["ev"] = turn.ev              # reporter: what the stream actually contained
            self._emit(rec)


class SSEScanner:
    """Finds text deltas in a copy of the stream. Never touches what is forwarded.

    `iter_raw()` hands us bytes exactly as the server sent them, which is right for forwarding
    and means a compressed response is unreadable until decompressed. So the COPY gets its own
    decompressor -- streaming, incremental, and entirely separate from the forwarded bytes.
    SSE is compressed per-event, so this yields deltas as they arrive; it costs microseconds,
    not latency.
    """

    def __init__(self, tee, verbose=False, encoding=None, turn=None):
        self.buf = b""
        self.tee = tee
        self.turn = turn      # per-request timing; see Tee.Turn
        self.verbose = verbose
        self.broken = None      # set when the copy CANNOT be read; feed() then no-ops loudly
        enc = (encoding or "").lower()
        if "gzip" in enc:
            self.dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
        elif "deflate" in enc:
            self.dec = zlib.decompressobj()
        elif "br" in enc:
            try:
                import brotli
                self.dec = brotli.Decompressor()
            except ImportError:
                # An unreadable stream must announce itself: scanning raw brotli bytes for "data: " lines recovers
                # a few fragments that look like text and silently drops the rest.
                self.dec = None
                self.broken = "brotli encoding but no brotli module (pip install brotli)"
        else:
            self.dec = None

    def feed(self, chunk):
        if self.broken:
            if self.broken is not True:
                print(f"[token-tap] TEE DISABLED: {self.broken}", flush=True)
                self.broken = True          # warn once, then stay silent
            return                          # never emit guesses from an unreadable stream
        if self.dec is not None:
            try:
                chunk = (self.dec.decompress(chunk) if hasattr(self.dec, 'decompress')
                         else self.dec.process(chunk))
            except Exception as e:
                # A bad copy must never affect forwarding, but it must never be SILENT either: one loud record,
                # then give up on this response.
                if not getattr(self, '_copy_lost_logged', False):
                    self._copy_lost_logged = True
                    try:
                        self.tee._emit({"event": "tap-copy-lost", "req": getattr(self.turn, 'req', None),
                                        "err": f"{type(e).__name__}: {e}"[:120]})
                    except Exception:
                        pass
                return
            if not chunk:
                return
        self.buf += chunk
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            s = line.decode("utf-8", "ignore").strip()
            if not s.startswith("data: "):
                continue
            payload = s[6:]
            if payload == "[DONE]":
                self.tee.end(self.turn)
                continue
            try:
                d = json.loads(payload)
            except json.JSONDecodeError:
                continue
            t = d.get("type")
            if self.turn is not None and t:
                self.turn.ev[t] = self.turn.ev.get(t, 0) + 1
                if t == "content_block_start":
                    bt = "cb:" + str((d.get("content_block") or {}).get("type"))
                    self.turn.ev[bt] = self.turn.ev.get(bt, 0) + 1
            if t == "message_start":
                # Token accounting arrives before any text. cache_read_input_tokens is the
                # number that explains TTFT variance: a cache hit skips most of prefill.
                msg = d.get("message") or {}
                self.tee.note_usage(self.turn, msg.get("usage"), msg.get("model"))
            if t == "content_block_delta" and d.get("delta", {}).get("type") == "text_delta":
                text = d["delta"].get("text", "")
                if text:
                    self.tee.text(text, self.turn)
                    if self.verbose:
                        print(f"  [{self.tee.count:4}] {text!r}", flush=True)
            elif t == "message_delta":
                sr = (d.get("delta") or {}).get("stop_reason")
                if sr and self.turn is not None:
                    self.turn.stop_reason = sr
            elif t == "message_stop":
                self.tee.end(self.turn)


def make_handler(client, tee, verbose):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _relay(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(n) if n else b""
            headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP_BY_HOP}
            # FOLD (opt-in, TAP_FOLD=1): splice the session's folded stretches out of the outgoing request and their
            # memories in (fold_apply.py; docs/DESIGN.md). Runs before marker placement, so the ladder seams the newest
            # memory. Any error -> body untouched.
            if os.environ.get("TAP_FOLD"):
                body = _fold_body(body, headers)

            # MARKER POLICY (opt-in, TAP_MARKER_POLICY=1). Claude Code marks the system prompt and the conversation end, so
            # a fold (an edit in the middle) would rewrite everything behind it. This re-places the cache_control
            # breakpoints (at most 4; the API refuses a fifth), all with a 1h TTL:
            #   1. the conversation end          — per-turn append reuse
            #   2. the end of the newest memory  — the deepest byte-stable folded prefix (else the head block)
            #   3. the last tool schema          — a system-prompt change can't take the tool schemas cold
            #   4. the last system block         — the floor
            # cache_control is request metadata: no message content changes. A parse failure leaves the body untouched.
            if os.environ.get("TAP_MARKER_POLICY") and len(body) > 100_000:
                try:
                    req = json.loads(body)
                    msgs = req.get("messages") or []
                    placed = []
                    # strip all existing markers
                    sysl = req.get("system")
                    if isinstance(sysl, list):
                        for p in sysl:
                            if isinstance(p, dict): p.pop("cache_control", None)
                    for mm in msgs:
                        cc = mm.get("content")
                        if isinstance(cc, list):
                            for blk in cc:
                                if isinstance(blk, dict):
                                    blk.pop("cache_control", None)
                                    inner = blk.get("content")   # tool_result blocks can carry their own
                                    if isinstance(inner, list):
                                        for ib in inner:
                                            if isinstance(ib, dict): ib.pop("cache_control", None)
                    for tdef in (req.get("tools") or []):
                        if isinstance(tdef, dict): tdef.pop("cache_control", None)
                    req.pop("cache_control", None)   # top-level automatic caching would be a 5th slot
                    def _mark(blk, label):
                        if isinstance(blk, dict) and not blk.get("cache_control"):
                            blk["cache_control"] = {"type": "ephemeral", "ttl": "1h"}
                            placed.append(label)
                            return True
                        return False
                    # 1. end: last block of the last list-content message
                    for mm in reversed(msgs):
                        if mm.get("role") == "system": continue   # mid-conversation system messages can't take one
                        cc = mm.get("content")
                        if isinstance(cc, list) and cc and isinstance(cc[-1], dict):
                            _mark(cc[-1], "end"); break
                    # 2. the seam ladder. Memories are recall PAIRS: the user question "What do you remember from
                    # earlier?" and the assistant memory. The seam is the END of the memory reply, so the cached prefix
                    # runs through it. Newest memory first (the deepest byte-stable prefix).
                    ladder = []
                    for mi in range(len(msgs) - 2, -1, -1):
                        # CC can put a role:"system" message between the question and the memory
                        nj = mi + 1
                        while nj < len(msgs) and msgs[nj].get("role") == "system": nj += 1
                        if nj >= len(msgs): continue
                        mu, ma = msgs[mi], msgs[nj]
                        cu, ca = mu.get("content"), ma.get("content")
                        # the LAST text block: memory 1's question shares its message with the context reminders
                        qt = cu if isinstance(cu, str) else next((b.get("text", "") for b in reversed(cu) if isinstance(b, dict) and b.get("type") == "text"), "") if isinstance(cu, list) else ""
                        if mu.get("role") == "user" and ma.get("role") == "assistant" \
                           and re.match(r"What do you remember from earlier\?(?: \((?:memory \d+|memories \d+–\d+)\))?$", qt or "") \
                           and isinstance(ca, list) and ca and isinstance(ca[-1], dict):
                            ladder.append((ca[-1], "memory"))
                    # fallback rung: the head block (CLAUDE.md context, or the first text block)
                    head_tb = []            # text blocks across the leading messages
                    for mm in msgs[:3]:
                        cc = mm.get("content")
                        if isinstance(cc, list):
                            head_tb += [b for b in cc
                                        if isinstance(b, dict) and b.get("type") == "text"]
                    for b in head_tb:
                        if "claudeMd" in b.get("text", "")[:200] \
                           or b.get("text", "").startswith("You are Claude"):
                            ladder.append((b, "block0")); break
                    else:
                        if head_tb: ladder.append((head_tb[0], "block0"))
                    # one seam rung, then 3. the TOOLS floor: a system-prompt change can't take the tool schemas cold
                    for blk, label in ladder:
                        if len(placed) >= 2: break
                        _mark(blk, label)
                    tl = req.get("tools")
                    if isinstance(tl, list) and tl and isinstance(tl[-1], dict) and len(placed) < 3:
                        _mark(tl[-1], "tools")
                    # 4. system floor: last system block
                    if isinstance(sysl, list) and len(placed) < 4:
                        for p in reversed(sysl):
                            if isinstance(p, dict) and p.get("type") == "text":
                                _mark(p, "system"); break
                    body = json.dumps(req, ensure_ascii=False).encode()
                    headers["Content-Length"] = str(len(body))
                    if os.environ.get("TAP_CAPTURE_DIR"):
                        try:
                            d = os.environ["TAP_CAPTURE_DIR"]
                            os.makedirs(d, mode=0o700, exist_ok=True)
                            with open(os.path.join(d, "marker-policy.log"), "a") as fh:
                                fh.write("%s policy placed=%s\n" % (
                                    time.strftime("%Y-%m-%d %H:%M:%S"), ",".join(placed)))
                        except Exception:
                            pass
                except Exception:
                    pass
            # CAPTURE (opt-in, TAP_CAPTURE_DIR): the FORWARDED body, after any adjustment above, so the capture shows what
            # was sent. MAIN-call bodies only (>100 KB filters out the small sidecar requests), the last 8, mode 0600.
            cap_dir = os.environ.get("TAP_CAPTURE_DIR")
            if cap_dir and len(body) > 100_000:
                try:
                    os.makedirs(cap_dir, mode=0o700, exist_ok=True)
                    name = os.path.join(cap_dir, "req-%.3f.json" % time.time())
                    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                    with os.fdopen(fd, "wb") as fh:
                        fh.write(body)
                    # the headers beside it; auth values are the one thing the tap never writes: names only
                    SENSITIVE = {"authorization", "x-api-key", "cookie", "proxy-authorization"}
                    # the FORWARDED dict, not self.headers: what was sent, not what arrived
                    hdrs = {k: ("<redacted>" if k.lower() in SENSITIVE else v)
                            for k, v in headers.items()}
                    hfd = os.open(name.replace("req-", "hdr-"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                    with os.fdopen(hfd, "w") as hh:
                        json.dump(hdrs, hh, indent=1)
                    for pref in ("req-", "hdr-"):
                        olds = sorted(f for f in os.listdir(cap_dir) if f.startswith(pref))
                        for f in olds[:-8]:
                            os.unlink(os.path.join(cap_dir, f))
                except OSError:
                    pass
            cap_path = os.environ.get("TAP_CAPTURE")
            if cap_path and body:
                try:
                    fd = os.open(cap_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                    with os.fdopen(fd, "wb") as fh:
                        fh.write(body)
                except OSError:
                    pass
            # Origin for all turn timing: the moment we hand the request upstream. Everything
            # downstream (TTFT, first byte, per-delta t) is measured from here.
            turn = tee.start_turn(time.time())
            # Lane fingerprint for consumers: the session's real turns carry a tools array, the CLI's small sidecar
            # requests don't. Head+tail peek only, never a full parse of a multi-MB body; the `"tools": [` shape
            # (a key, not prose) keeps conversation text that merely mentions tools from counting.
            try:
                peek = body[:8192].decode("utf-8", "replace") + body[-8192:].decode("utf-8", "replace")
                # on a large request neither window sees the `"tools": [` key itself, but the tail window lands
                # INSIDE the array, where every tool definition carries input_schema
                turn.has_tools = bool(re.search(r'"tools"\s*:\s*\[', peek)) or '"input_schema"' in peek
                mt = re.search(r'"max_tokens"\s*:\s*(\d+)', peek)
                turn.max_tokens = int(mt.group(1)) if mt else None
                # Ghost detection: the suggestion engine replays the WHOLE conversation on the session model, so only
                # its final instruction distinguishes it. It predicts USER text; a voice consumer that read it aloud
                # would be impersonating the person being spoken to.
                if is_side_lane(body):
                    turn.is_ghost = True
            except Exception:
                pass

            headers_sent = False
            try:
                # stream() + iter_raw(): bytes as they arrive, still encoded exactly as the
                # server sent them. httpx owns chunked-transfer framing on the way in.
                with client.stream(self.command, UPSTREAM + self.path,
                                   headers=headers, content=body, timeout=600.0) as up:
                    self.send_response(up.status_code)
                    headers_sent = True
                    for k, v in up.headers.items():
                        if k.lower() in HOP_BY_HOP:
                            continue
                        self.send_header(k, v)
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()

                    scanner = SSEScanner(tee, verbose, up.headers.get("content-encoding"), turn)

                    for chunk in up.iter_raw():
                        if not chunk:
                            continue
                        # FORWARD FIRST, parse second: the client is never held up by the tee.
                        self.wfile.write(b"%X\r\n" % len(chunk) + chunk + b"\r\n")
                        self.wfile.flush()
                        tee.mark_first_byte(turn)   # cheap + idempotent; measures prefill, not gen
                        # iter_raw() is undecoded, so a gzip response is unreadable here. That is
                        # the right trade: forwarding fidelity beats tee coverage. The API sends
                        # SSE uncompressed in practice; if a response IS encoded, the tee simply
                        # finds no `data:` lines and stays quiet rather than corrupting anything.
                        scanner.feed(chunk)

                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                return
            except Exception as e:
                # Once headers are out we are mid-chunked-stream: a second status line here
                # would be written INTO the body as garbage. Close and let the client's SSE
                # error handling see a truncated stream, which it already understands.
                if headers_sent:
                    self.close_connection = True
                    return
                try:
                    msg = json.dumps({"type": "error", "error": {
                        "type": "api_error", "message": f"token-tap: {e}"}}).encode()
                    self.send_response(502)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(msg)))
                    self.end_headers()
                    self.wfile.write(msg)
                except Exception:
                    pass

        # every method the client may use goes upstream; one that is missing here would be answered 501 by the tap
        do_POST = do_GET = do_PUT = do_PATCH = do_DELETE = _relay

        def log_message(self, *a):
            pass                    # never log headers; the bearer token lives there

    return Handler


def main():
    ap = argparse.ArgumentParser(description="Pass-through relay that tees assistant text deltas.")
    ap.add_argument("--port", type=int, default=8907)
    ap.add_argument("--out", default=None,
                    help="delta sink; defaults to /tmp/token-deltas[-<presence>].jsonl")
    ap.add_argument("--presence", default=None,
                    help="label for this stream lane (per-presence, not per-identity)")
    ap.add_argument("--fifo", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()

    if not a.out:
        suffix = f"-{a.presence}" if a.presence else ""
        a.out = f"/tmp/token-deltas{suffix}.jsonl"

    tee = Tee(a.out, fifo=a.fifo)
    # One client, connection pooling kept warm -- a fresh TLS handshake per turn would be real,
    # avoidable latency in the forwarding path.
    client = httpx.Client(http2=False, timeout=600.0)
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(client, tee, a.verbose))
    srv.daemon_threads = True

    print(f"token-tap on 127.0.0.1:{a.port} → {UPSTREAM}")
    print(f"  deltas → {a.out}{' (fifo)' if a.fifo else ''}")
    print(f"  use:  ANTHROPIC_BASE_URL=http://127.0.0.1:{a.port} claude\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print(f"\nstopped. {tee.count} deltas teed.")


if __name__ == "__main__":
    main()
