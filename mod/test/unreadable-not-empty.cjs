// "Unreadable reads as empty, then overwrites": readJson's null for a list that exists would make the next fold a
// one-spec list over every earlier memory. Each door of that class is tested here against a fake $.fs that fails the
// way Claude Code's does
// (2.1.332: "$.fs.read(<p>) failed: <errno>"; `exists` is a stat that reports ANY error as false; `write` truncates in
// place, then writes, so a crash mid-write leaves a torn file).
//   F3  readList asked `exists` first: a transient stat error read as "no specs"
//   F1  writeList swallowed a failed read of the old index and rewrote every sealed shard in place
//   F2  a crash mid-index-write left a torn index and no way back. Now `<stem>.next.json` holds the exact text being
//       committed, and a torn index that is a PREFIX of it is served from it. Anything else unparseable throws:
//       serving an older generation on ANY unparseable index silently rolls back on a hand-edit typo or two
//       overlapping writers, and the next fold overwrites the newest memory's shard
//   caps.json: session.start's `readJson ?? []` turned an unreadable file into [], and the next announcement wrote [one]
// Run: node test/unreadable-not-empty.cjs [register.js]
const fs = require("fs")
const src = fs.readFileSync(process.argv[2] || __dirname + "/../hooks/register.js", "utf8")
const CAP = 4194304
let fails = 0, passes = 0
const check = (name, ok, d = "") => { console.log((ok ? "PASS " : "FAIL ") + name + (ok ? "" : "  " + String(d).slice(0, 300))); ok ? passes++ : fails++ }

// a fake $ (in memory only: nothing here touches a real disk). `bad` maps a path to an errno its stat and read fail
// with (exists → false, as CC's does); `tornOn` makes that path's next write leave its first `tornFrac` (default half) and
// throw; `hold` runs once INSIDE the next index write, between the truncate-and-half and the rest (a second writer).
const D = "/state"
function fake(files = new Map()) {
  const st = { files, writes: [], bad: new Map(), badOnce: new Map(), tornOn: null, tornFrac: null, hold: null }
  const fail = (p) => { const e = st.badOnce.get(p) ?? st.bad.get(p); if (st.badOnce.has(p)) st.badOnce.delete(p); return e }
  const $ = {
    session: { id: async () => "sid", surfaces: async () => [1] },
    env: { get: async (k) => (k === "HOME" ? "/home/op" : undefined) },
    command: { register: async () => {} },
    ui: { log: () => {} },
    clock: { now: async () => Date.parse("2026-11-25T00:00:00Z"), after: () => ({ cancel() {} }) },
    fs: {
      exists: async (p) => st.bad.has(p) ? false : st.files.has(p),
      read: async (p) => {
        const e = fail(p); if (e) throw new Error(`$.fs.read(${p}) failed: ${e}`)
        if (!st.files.has(p)) throw new Error(`$.fs.read(${p}) failed: ENOENT`)
        const t = st.files.get(p); if (Buffer.byteLength(t) > CAP) throw new Error(`$.fs.read: ${p} refused: the file is over the ${CAP}-byte limit`); return t
      },
      write: async (p, t) => {
        const n = Buffer.byteLength(t, "utf8"); if (n > CAP) throw new Error(`$.fs.write: ${p} refused: ${n} bytes is over the ${CAP}-byte limit`)
        if (st.tornOn && p.endsWith(st.tornOn)) { st.tornOn = null; st.files.set(p, t.slice(0, Math.floor(t.length * (st.tornFrac ?? 0.5)))); throw new Error("simulated crash mid-write") }
        if (st.hold && p === IDX) { const h = st.hold; st.hold = null; st.files.set(p, t.slice(0, t.length >> 1)); await h() }
        st.writes.push(p); st.files.set(p, t)
      },
    },
  }
  return { $, st }
}

// lift what the mod runs (never re-typed here), as test/specs-size.cjs does
const grabFn = (name) => { const i = src.indexOf(`function ${name}(`); return i < 0 ? "" : src.slice(src.lastIndexOf("\n", i) + 1, src.indexOf("\n}\n", i) + 2) }
const line = (pat) => src.split("\n").find((l) => l.trim().startsWith(pat)) ?? ""
const lineHas = (pat) => src.split("\n").find((l) => l.includes(pat)) ?? ""
const env = [
  "const dir = async ($) => " + JSON.stringify(D),
  line("const readJson ="), line("const ENOENT ="), grabFn("readJsonOrNull"), grabFn("readIndex"),
  line("const FS_CAP ="),
  ...["utf8Bytes", "shardKey", "shardPlan", "readList", "writeList"].map(grabFn),
  line("const readSpecs ="), line("const writeSpecs ="), grabFn("note"),
].join("\n")
const foldWrite = lineHas("[...specs, spec]").trim()
const mk = (body) => new Function("$", "specs", "spec", `${env}\nreturn (async () => { ${body} })()`)
const run = { fold: ($, specs, spec) => mk(foldWrite)($, specs, spec), readSpecs: ($) => mk("return await readSpecs($)")($) }

const spec = (k, n = 11000) => ({ id: `2026-11-25T00:00:${String(k).padStart(4, "0")}Z-${k}`, n: k, memory: `I remember memory ${k} — ` + "and the work held. ".repeat(Math.ceil(n / 19)).slice(0, n), cut: { text: `prompt ${k}` }, at: `t${k}` })
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b)
const IDX = `${D}/fold-specs.json`
// n specs the way a live session has them: one bulk write (the migration: every sealed shard in slot a, its only copy),
// then folds one at a time (the last shard alternating a/b)
async function grown(n) {
  const { $, st } = fake(); let specs = []; for (let k = 1; k <= n - 6; k++) specs.push(spec(k))
  await mk("await writeSpecs($, specs)")($, specs)
  for (let k = n - 5; k <= n; k++) { const s = spec(k); await run.fold($, specs, s); specs = [...specs, s] }
  return { $, st, specs }
}

;(async () => {
  // F3. The index is there; one stat/read fails (EACCES, EBUSY). That is not "no specs".
  try {
    const { $, st, specs } = await grown(400)
    st.bad.set(IDX, "EACCES")
    let got = null, err = null
    try { got = await run.readSpecs($) } catch (e) { err = e }
    check("F3: an index whose stat and read fail (EACCES) throws, not [] ", !!err, got && `got ${got.length} of ${specs.length}`)
    st.bad.clear()
    check("F3: …and reads whole once the error clears", same(await run.readSpecs($), specs))
    const { $: $2 } = fake()
    check("F3: a truly missing index (ENOENT) is still [] (a fresh session)", (await run.readSpecs($2)).length === 0)
    const { $: $3, st: st3 } = fake(); st3.bad.set(IDX, "EBUSY")
    let e3 = null; try { await run.readSpecs($3) } catch (e) { e3 = e }
    check("F3: EBUSY on a missing-looking index throws too (only ENOENT means absent)", !!e3)
  } catch (e) { check("F3 section ran to the end", false, e?.stack ?? e) }

  // F1. writeList's own read of the old index fails once (a transient error between readSpecs and the write).
  try {
    const { $, st, specs } = await grown(400)
    const idx = JSON.parse(st.files.get(IDX)), sealed = idx.shards.slice(0, -1).map((s) => `${D}/${s.file}`)
    const before = new Map(sealed.map((p) => [p, st.files.get(p)]))
    st.writes.length = 0; st.badOnce.set(IDX, "EIO")
    let err = null; try { await run.fold($, specs, spec(401)) } catch (e) { err = e }
    const touched = st.writes.filter((p) => sealed.includes(p))
    check("F1: a fold whose read of the old index fails (EIO) refuses, not proceeds", !!err, `wrote ${st.writes.length} files`)
    // nothing at all: a blind write goes to slot a, and after a migration slot a IS each sealed shard's only copy
    check(`F1: …and nothing is written (no shard rewritten blind, ${sealed.length} sealed ones intact)`, st.writes.length === 0 && touched.length === 0 && sealed.every((p) => st.files.get(p) === before.get(p)), st.writes.map((p) => p.slice(D.length + 1)))
    check("F1: …the list still reads as it was", same(await run.readSpecs($), specs))
    await run.fold($, specs, spec(401))
    check("F1: …and the next fold lands", same(await run.readSpecs($), [...specs, spec(401)]))
  } catch (e) { check("F1 section ran to the end", false, e?.stack ?? e) }

  // F2. A crash inside the index write: truncate-then-write leaves part of an index. The rule: a read is NEVER fewer
  // than the last committed list (and agrees with it member for member), and never throws for our own torn commit.
  const atLeast = (r, committed) => Array.isArray(r) && r.length >= committed.length && same(r.slice(0, committed.length), committed)
  const parses = (t) => { try { JSON.parse(t); return true } catch { return false } }
  const notes = (st, v) => [...st.files.keys()].filter((p) => p.endsWith(`-${v}.json`))
  try {
    const { $, st, specs } = await grown(400)
    st.tornOn = "/fold-specs.json"
    let err = null; try { await run.fold($, specs, spec(401)) } catch (e) { err = e }
    check("F2: setup: the index write died half-written", !!err && !parses(st.files.get(IDX)))
    let got = null, e2 = null
    try { got = await run.readSpecs($) } catch (e) { e2 = e }
    check("F2: a torn index of our own commit reads, never fewer than the last committed list (400)", atLeast(got, specs), e2 ?? (got && got.length))
    check("F2: …it is the torn commit itself (401: every shard it names was written before .next)", !!got && same(got, [...specs, spec(401)]), got && got.length)
    check("F2: …the index is written back whole, and an index-recovered note says so", parses(st.files.get(IDX)) && notes(st, "index-recovered").length === 1, notes(st, "index-recovered"))
    let cur = got ?? specs
    let e3 = null; try { await run.fold($, cur, spec(402)); cur = [...cur, spec(402)] } catch (e) { e3 = e }
    check("F2: …the next fold lands on it", !e3 && same(await run.readSpecs($), cur), e3)
    // many generations, each 3rd commit torn at a random byte (0 and the last byte included): never fewer, never a throw
    let seed = 7; const rnd = () => (seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648
    let committed = cur, bad = 0, threw = 0
    for (let k = 403; k <= 450; k++) {
      if (k % 3 === 0) { st.tornOn = "/fold-specs.json"; st.tornFrac = k === 405 ? 0 : k === 408 ? 0.9999 : rnd() }
      try { await run.fold($, cur, spec(k)); committed = [...cur, spec(k)] } catch {}
      const r = await run.readSpecs($).catch(() => { threw++; return null })
      if (!atLeast(r, committed)) bad++
      cur = r ?? cur; if (r) committed = r
    }
    st.tornFrac = null
    check("F2: 48 more folds, every 3rd torn at a random byte: no read fewer than the last committed, none threw", bad === 0 && threw === 0, `${bad} short, ${threw} threw`)
    st.bad.set(IDX, "EACCES")
    let e4 = null; try { await run.readSpecs($) } catch (e) { e4 = e }
    check("F2: an index that can't be READ (EACCES) does not fall back to .next", !!e4)
    st.bad.clear()
  } catch (e) { check("F2 section ran to the end", false, e?.stack ?? e) }

  // F2b (repro rv/repro/rollback.cjs). An index unparseable for any OTHER reason — a hand repair with one stray
  // character — must throw, never be served one generation old: the next fold would commit the older list and write
  // the newest memory's shard slot over.
  try {
    const { $, st, specs } = await grown(400)
    const good = st.files.get(IDX), shardFiles = [...st.files.keys()].filter((p) => /fold-specs-\d{3}\.[ab]\.json$/.test(p))
    const before = new Map(shardFiles.map((p) => [p, st.files.get(p)]))
    st.files.set(IDX, good.replace(`"count": ${specs.length}`, `"count": ${specs.length},`))
    let got = null, err = null; try { got = await run.readSpecs($) } catch (e) { err = e }
    check("F2b: a 1-character hand-edit typo in the index throws (not an older list)", !!err, got && `served ${got.length} specs`)
    st.writes.length = 0
    let e2 = null; try { await run.fold($, got ?? specs, spec(401)) } catch (e) { e2 = e }
    check("F2b: …a fold on top refuses and writes nothing (no shard slot overwritten)", !!e2 && st.writes.length === 0 && shardFiles.every((p) => st.files.get(p) === before.get(p)), st.writes.map((p) => p.slice(D.length + 1)))
    st.files.set(IDX, good)
    check("F2b: …and with the index fixed by hand, all 400 read whole", same(await run.readSpecs($), specs))
    // the same typo, but in an index that is the text .next holds cut short and then edited: still not a prefix, throws
    st.files.set(IDX, good.slice(0, good.length >> 1) + "x")
    let e3 = null; try { await run.readSpecs($) } catch (e) { e3 = e }
    check("F2b: a truncated index with one foreign byte after the cut throws too", !!e3)
    st.files.set(IDX, good)
  } catch (e) { check("F2b section ran to the end", false, e?.stack ?? e) }

  // F2c (repro rv/repro/overlap.cjs). Writer B reads and commits while writer A is inside its index write. Whatever
  // happens, the end state either throws or is consistent: a list whose every member is the text written for its id.
  try {
    const { $, st, specs } = await grown(60)
    let bSaw = null
    st.hold = async () => { try { const b = await run.readSpecs($); bSaw = b.length; await run.fold($, b, spec(100)) } catch (e) { bSaw = "threw" } }
    await run.fold($, specs, spec(61))   // A commits 61; B runs inside A's index write
    // B may lose its own write (two writers on one list is the race), but it must never overwrite a shard A's index
    // names: on 5298394 B was served .prev (60), wrote into A's newest slot, and the list then threw for good, id-61 gone
    let end = null, why = null; try { end = await run.readSpecs($) } catch (e) { why = e }
    const consistent = !!end && end.every((x) => same(x, spec(x.n))) && new Set(end.map((x) => x.id)).size === end.length
    check("F2c: two writers overlapping: the end reads and is consistent (every member its own text)", consistent, `B read ${bSaw}; end ${end ? end.length : String(why).slice(0, 120)}`)
    check("F2c: …and holds A's committed list (61), its newest memory included", atLeast(end, [...specs, spec(61)]), end && end.length)
  } catch (e) { check("F2c section ran to the end", false, e?.stack ?? e) }

  // writeList's guard: an index that parses but is neither a list nor a shard index is never written over
  try {
    const { $, st } = fake(new Map([[IDX, JSON.stringify({ hand: "made", shards: "?" })]]))
    let err = null; try { await mk("await writeSpecs($, specs)")($, [spec(1)]) } catch (e) { err = e }
    check("guard: writeList over an index that is neither a list nor a shard index throws and writes nothing", !!err && st.writes.length === 0, st.writes)
  } catch (e) { check("guard section ran to the end", false, e?.stack ?? e) }

  // caps.json: the real handlers (session.start, prompt.attachment), loaded from the module with a fake `on`.
  try {
    const handlers = {}
    const mod = { exports: {} }
    new Function("module", src.replace(/^export function register/m, "function register") + "\nmodule.exports = { register }")(mod)
    mod.exports.register((ev, a, b) => { handlers[ev] = b ?? a })
    const SD = "/home/op/.claude/fold-mod/s/sid"   // the module's default state dir (HOME from the fake), in the fake's memory only
    const old = [1, 2, 3].map((k) => ({ type: "skill_listing", h: `h${k}`, text: `The following skills are available for use with the Skill tool:\n\n- s${k}: x` }))
    const { $, st } = fake(new Map([[`${SD}/caps.json`, JSON.stringify(old)]]))
    st.bad.set(`${SD}/caps.json`, "EACCES")
    await handlers["session.start"]($, {}, async (e) => e)
    st.bad.clear()   // readable again by the next announcement: the in-memory [] must not be what is written
    await handlers["prompt.attachment"]($, { type: "skill_listing", text: "The following skills are available for use with the Skill tool:\n\n- s4: new" }, async (e) => e)
    const after = JSON.parse(st.files.get(`${SD}/caps.json`))
    check("caps: an unreadable caps.json at session.start is not taken for [] (the next announcement keeps the old 3)", after.length === 4 && same(after.slice(0, 3), old), `${after.length} entries`)
    // and while it stays unreadable, nothing is written over it
    const { $: $2, st: st2 } = fake(new Map([[`${SD}/caps.json`, JSON.stringify(old)]]))
    st2.bad.set(`${SD}/caps.json`, "EIO")
    await handlers["session.start"]($2, {}, async (e) => e)
    await handlers["prompt.attachment"]($2, { type: "skill_listing", text: "The following skills are available for use with the Skill tool:\n\n- s5: new" }, async (e) => e)
    check("caps: while caps.json stays unreadable, no announcement writes over it", st2.files.get(`${SD}/caps.json`) === JSON.stringify(old), st2.files.get(`${SD}/caps.json`)?.slice(0, 120))
    const { $: $3, st: st3 } = fake()
    await handlers["session.start"]($3, {}, async (e) => e)
    await handlers["prompt.attachment"]($3, { type: "skill_listing", text: "The following skills are available for use with the Skill tool:\n\n- s6: new" }, async (e) => e)
    check("caps: no caps.json at all (a fresh session) starts one", (JSON.parse(st3.files.get(`${SD}/caps.json`) ?? "[]")).length === 1)
  } catch (e) { check("caps section ran to the end", false, e?.stack ?? e) }

  console.log(fails ? `${fails} FAILED, ${passes} passed` : `ALL GREEN (${passes})`); process.exit(fails ? 1 : 0)
})().catch((e) => { console.log("FAIL threw: " + (e?.stack ?? e)); process.exit(1) })
