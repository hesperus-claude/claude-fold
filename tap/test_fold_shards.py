"""fold-specs.json / fold-merges.json in the sharded layout the fold mod writes (its hooks API moves at most 4 MiB per
read or write). The shards here are written by the mod's OWN writeList,
run under node against the real filesystem with the cap enforced, so the two sides can't drift apart.

Usage: python3 test_fold_shards.py [path/to/fold/hooks/register.js] [state-dir-to-copy]
  state-dir-to-copy: optional, a COPY of a real session's state (fold-specs.json, fold-merges.json, fold-pins.json);
  the test copies it again into its own temp dir and never writes to it.
Set TMPDIR to keep temp files off /tmp."""
import importlib.util, json, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fold_apply as fa

REG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "..", "mod", "hooks", "register.js")
REAL = sys.argv[2] if len(sys.argv) > 2 else None
CAP = 4194304
fails = []


def check(name, ok, d=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else "  " + str(d)[:300]))
    if not ok:
        fails.append(name)


# the mod's readList/writeList, lifted from register.js exactly as test/specs-size.cjs does, over a real-fs $
NODE = r"""
const fs = require("fs"), [reg, op, d, name, src] = process.argv.slice(1)
const s = fs.readFileSync(reg, "utf8"), CAP = 4194304
const grabFn = (n) => { const i = s.indexOf(`function ${n}(`); if (i < 0) throw new Error("no " + n); return s.slice(s.lastIndexOf("\n", i) + 1, s.indexOf("\n}\n", i) + 2) }
const line = (p) => s.split("\n").find((l) => l.trim().startsWith(p))
const $ = { fs: {
  exists: async (p) => fs.existsSync(p),
  read: async (p) => { const t = fs.readFileSync(p); if (t.length > CAP) throw new Error(`the file is over the ${CAP}-byte limit`); return t.toString("utf8") },
  write: async (p, t) => { const n = Buffer.byteLength(t); if (n > CAP) throw new Error(`${n} bytes is over the ${CAP}-byte limit`); fs.writeFileSync(p, t) } } }
const env = [line("const ENOENT ="), grabFn("readIndex"), line("const FS_CAP ="), ...["utf8Bytes", "shardKey", "shardPlan", "readList", "writeList"].map(grabFn)].join("\n")
const f = new Function("$", "op", "d", "name", "src", "fs", `${env}
return (async () => {
  if (op === "append") { const list = await readList($, d, name); const extra = JSON.parse(fs.readFileSync(src, "utf8")); await writeList($, d, name, [...list, ...extra]); return list.length + extra.length }
  if (op === "read") { const list = await readList($, d, name); fs.writeFileSync(src, JSON.stringify(list)); return list.length }
})()`)
f($, op, d, name, src, fs).then((n) => console.log(n)).catch((e) => { console.error(String(e)); process.exit(2) })
"""


def node(op, d, name, src):
    r = subprocess.run(["node", "-e", NODE, REG, op, d, name, src], capture_output=True, text=True, timeout=120)
    if r.returncode:
        raise RuntimeError("node %s: %s" % (op, r.stderr.strip()[:300]))
    return int(r.stdout.strip())


def spec(k, n=11000):
    mem = ("I remember memory %d — the \U0001FA97 fold, 経験 %d. " % (k, k)) + ("Then the work held. " * (n // 20))
    return {"id": "2026-11-24T00:00:%04dZ-%d" % (k, k), "n": k, "memory": mem, "cut": {"text": "prompt %d" % k, "lastTool": None}, "at": "t%d" % k}


tmp = tempfile.mkdtemp(prefix="fold-shards-")
try:
    # 1. the old layout still reads
    d = os.path.join(tmp, "old"); os.makedirs(d)
    old = [spec(k) for k in range(1, 6)]
    json.dump(old, open(os.path.join(d, "fold-specs.json"), "w"), indent=1)
    check("old single-array fold-specs.json loads", fa.load_list(d, "fold-specs.json") == old)

    # 2. the mod shards a list past the cap; Python reads every memory back byte for byte
    d = os.path.join(tmp, "big"); os.makedirs(d)
    big = [spec(k) for k in range(1, 451)]
    src = os.path.join(tmp, "extra.json"); json.dump(big, open(src, "w"))
    node("append", d, "fold-specs.json", src)
    got = fa.load_list(d, "fold-specs.json")
    check("450 specs written by the mod (%.1f MiB as one file) load identically" % (len(json.dumps(big, indent=1).encode()) / 1048576),
          got == big and all(a["memory"].encode() == b["memory"].encode() for a, b in zip(got, big)), len(got))
    sizes = [os.path.getsize(os.path.join(d, f)) for f in os.listdir(d) if f != "fold-specs.json"]
    check("every file the mod wrote is under the cap", all(s <= CAP for s in sizes) and os.path.getsize(os.path.join(d, "fold-specs.json")) < 16384, sizes)
    idx = json.load(open(os.path.join(d, "fold-specs.json")))

    # 3. a missing shard is ValueError, never FileNotFoundError (the tap reads FileNotFoundError as "nothing folded")
    victim = os.path.join(d, idx["shards"][1]["file"]); keep = victim + ".keep"
    os.rename(victim, keep)
    try:
        fa.load_list(d, "fold-specs.json"); e = None
    except Exception as x:
        e = x
    check("a missing shard raises ValueError (not FileNotFoundError, not a partial list)", isinstance(e, ValueError) and not isinstance(e, FileNotFoundError), repr(e))
    os.rename(keep, victim)
    # 4. a shard that doesn't match its entry (a writer mid-flight, a hand edit) raises
    g = json.load(open(victim)); json.dump(g[:-1], open(victim, "w"))
    try:
        fa.load_list(d, "fold-specs.json"); e = None
    except Exception as x:
        e = x
    check("a shard that doesn't match its index entry raises ValueError", isinstance(e, ValueError), repr(e))
    json.dump(g, open(victim, "w"), indent=1)
    try:
        fa.load_list(os.path.join(tmp, "nowhere"), "fold-specs.json"); e = None
    except Exception as x:
        e = x
    check("no index at all is FileNotFoundError (a session with nothing folded)", isinstance(e, FileNotFoundError), repr(e))

    # 5. the tap: sharded specs reach apply(); an unreadable shard falls back to the last good list, never to []
    os.environ["TAP_FOLD_DIR"] = os.path.join(tmp, "tap")
    sp = importlib.util.spec_from_file_location("tap", os.path.join(HERE, "token-tap.py")); tap = importlib.util.module_from_spec(sp); sp.loader.exec_module(tap)
    sid = "12345678-1234-1234-1234-123456789abc"
    td = os.path.join(tmp, "tap", "s", sid); shutil.copytree(d, td)
    seen = []
    tap.fold_apply.apply = lambda msgs, cfg: (seen.append(len(cfg["folds"])), (msgs, []))[1]
    body = json.dumps({"metadata": {"user_id": json.dumps({"session_id": sid})}, "messages": [{"role": "user", "content": "hi"}]}).encode()
    tap._fold_body(body, {})
    check("the tap hands apply() all 450 sharded specs", seen[-1:] == [450], seen)
    os.remove(os.path.join(td, idx["shards"][2]["file"])); seen.clear()
    tap._fold_body(body, {})
    check("…and with a shard gone it keeps the last good list (450), not []", seen[-1:] == [450], seen)

    # 6. the guard script still counts memories (the state dir pointed at the temp dir)
    shutil.copytree(d, os.path.join(tmp, "gs", "s", "bigsid"))
    r = subprocess.run(["bash", os.path.join(HERE, "fold-guard.sh"), "bigsid"], capture_output=True, text=True,
                       env={**{k: v for k, v in os.environ.items() if k != "FORCE_TRIM_FOLDED"}, "TAP_FOLD_DIR": os.path.join(tmp, "gs")})
    check("fold-guard.sh refuses a session with 450 sharded memories, and counts them", r.returncode == 3 and "450 folded" in r.stderr, (r.returncode, r.stderr))

    # 7. a real session's state (a copy of a copy): migrate it, push it past the cap, compare everything
    if REAL:
        rd = os.path.join(tmp, "notes", "s", "real"); shutil.copytree(REAL, rd)   # the ledger also writes ../../FOLDS.md
        before = fa.load_list(rd, "fold-specs.json"); mbefore = fa.load_list(rd, "fold-merges.json")
        check("real: old-layout specs and merges load (%d specs, %d merges)" % (len(before), len(mbefore)), isinstance(before, list) and len(before) > 0)
        pins = json.load(open(os.path.join(rd, "fold-pins.json")))
        fps0 = [fa._spec_fp(s) for s in before]
        nxt = [spec(10000 + k) for k in range(3)]
        json.dump(nxt, open(src, "w"))
        node("append", rd, "fold-specs.json", src)
        json.dump([], open(src, "w"))
        node("append", rd, "fold-merges.json", src)   # migration of merges: rewrite with nothing added
        after = fa.load_list(rd, "fold-specs.json"); mafter = fa.load_list(rd, "fold-merges.json")
        check("real: the mod's next write shards specs; all %d old memories identical byte for byte, +3 new" % len(before),
              after[:len(before)] == before and after[len(before):] == nxt and all(a["memory"].encode() == b["memory"].encode() for a, b in zip(after, before)))
        check("real: merges sharded, identical", mafter == mbefore)
        check("real: spec fingerprints (pin keys) unchanged; %d of %d pins still find their spec" % (sum(f in pins for f in fps0), len(pins)),
              [fa._spec_fp(s) for s in after[:len(before)]] == fps0)
        check("real: merge fingerprints unchanged", [fa.merge_fp(m) for m in mafter] == [fa.merge_fp(m) for m in mbefore])
        check("real: the specs went past the cap and every file is under it",
              len(json.dumps(after, indent=1).encode()) > CAP and all(os.path.getsize(os.path.join(rd, f)) <= CAP for f in os.listdir(rd) if f.startswith("fold-") and not f.startswith("fold-tap.log")))
        # and the mod's own reader agrees with Python's
        out = os.path.join(tmp, "js-read.json")
        node("read", rd, "fold-specs.json", out)
        check("real: the mod's readList returns the same list", json.load(open(out)) == after)
        # the ledger builds from the sharded layout
        lg = subprocess.run(["python3", os.path.join(HERE, "fold-ledger.py"), rd], capture_output=True, text=True, timeout=60)
        led = open(os.path.join(rd, "FOLDS.md")).read() if os.path.exists(os.path.join(rd, "FOLDS.md")) else ""
        check("real: fold-ledger.py builds FOLDS.md with a row per live spec", lg.returncode == 0 and led.count("live (the tap") >= len(after), (lg.returncode, lg.stderr[-200:], led.count("live (the tap")))
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print("%d FAILED" % len(fails) if fails else "ALL GREEN")
sys.exit(1 if fails else 0)
