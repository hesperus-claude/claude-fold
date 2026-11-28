// fold-specs.json / fold-merges.json past the hooks API's 4 MiB cap (at 4,207,658 bytes every fold was refused).
// Runs the register.js lines the mod really uses — the fold's spec write, the merge write, readSpecs,
// the archive step — against a fake $.fs that refuses a read or write over 4194304 bytes the way Claude Code's does.
// On the base commit the first check is the incident itself (the write is refused). Run: node test/specs-size.cjs [register.js]
const fs = require("fs")
const src = fs.readFileSync(process.argv[2] || __dirname + "/../hooks/register.js", "utf8")
const CAP = 4194304
let fails = 0, passes = 0
const check = (name, ok, d = "") => { console.log((ok ? "PASS " : "FAIL ") + name + (ok ? "" : "  " + String(d).slice(0, 300))); ok ? passes++ : fails++ }

// ── a fake $ whose fs enforces the cap on both sides (CC 2.1.331: read throws "the file is over the N-byte limit",
// write throws "N bytes is over the N-byte limit"). `failOn` makes one path's write throw, to stand in for a crash.
const D = "/state"
function fake(files = new Map()) {
  const st = { files, writes: [], failOn: null }
  const $ = {
    session: { id: async () => "sid" },
    fs: {
      exists: async (p) => st.files.has(p),
      read: async (p) => { if (!st.files.has(p)) throw new Error(`$.fs.read(${p}) failed: ENOENT`); const t = st.files.get(p); if (Buffer.byteLength(t) > CAP) throw new Error(`$.fs.read: ${p} refused: the file is over the ${CAP}-byte limit`); return t },
      write: async (p, t) => { const n = Buffer.byteLength(t, "utf8"); if (n > CAP) throw new Error(`$.fs.write: ${p} refused: ${n} bytes is over the ${CAP}-byte limit`); if (st.failOn && p.endsWith(st.failOn)) throw new Error("simulated crash"); st.writes.push(p); st.files.set(p, t) },
    },
  }
  return { $, st }
}

// ── lift what the mod runs. Every helper is taken from the source, never re-typed here.
const grabFn = (name) => { const i = src.indexOf(`function ${name}(`); return i < 0 ? "" : src.slice(src.lastIndexOf("\n", i) + 1, src.indexOf("\n}\n", i) + 2) }
const line = (pat) => src.split("\n").find((l) => l.trim().startsWith(pat)) ?? ""
const lineHas = (pat) => src.split("\n").find((l) => l.includes(pat)) ?? ""
const env = [
  "const dir = async ($) => " + JSON.stringify(D),
  line("const readJson ="), line("const ENOENT ="), grabFn("readJsonOrNull"), grabFn("readIndex"),   // grabFn is "" on a base without them
  line("const FS_CAP ="),
  ...["utf8Bytes", "shardKey", "shardPlan", "readList", "writeList"].map(grabFn),
  line("const readSpecs ="), line("const writeSpecs ="), line("const specsFile ="),
  line("const readMerges ="), line("const writeMerges ="), line("const mergesFile ="),
].join("\n")
// the fold's write, exactly as invisibleFold has it, and maybeLevel's
const foldWrite = lineHas("[...specs, spec]").trim()
const levelWrite = lineHas("[...merges, m]").trim()
if (!foldWrite || !levelWrite) { console.log("FAIL the spec/merge write lines were not found (did they move?)"); process.exit(1) }
const mk = (body) => new Function("$", "specs", "spec", "merges", "m", `${env}\nreturn (async () => { ${body} })()`)
const run = {
  fold: ($, specs, spec) => mk(foldWrite)($, specs, spec),
  level: ($, merges, m) => mk(levelWrite)($, null, null, merges, m),
  readSpecs: ($) => mk("return await readSpecs($)")($),
  readMerges: ($) => mk("return await readMerges($)")($),
}

// ── data shaped like the live session's: ~11k-char prose memories, some multi-byte (em dashes, emoji, CJK)
const prose = (k, n) => `I remember memory ${k} — the 🪗 fold, 経験 ${k}. ` + "Then we went on and the work held. ".repeat(Math.ceil(n / 35)).slice(0, n)
const spec = (k, n = 11000) => ({ id: `2026-11-24T00:00:${String(k).padStart(4, "0")}Z-${k}`, n: k, memory: prose(k, n), cut: { text: `prompt ${k}`, lastTool: null }, head: k, cutRow: k + 1, rowsHash: "h" + k, foldReal: 40000, at: `t${k}` })
const merge = (k) => ({ members: [`m${k}`], from: k, to: k + 5, level: 2, memory: prose(k, 20000), tokBefore: 30000, at: `2026-11-24T01:${String(k).padStart(4, "0")}Z` })
const asOld = (list) => JSON.stringify(list, null, 1)   // the old layout, as the base code wrote it
// the incident's size: an old single file just under the cap, the next spec pushing it over
let base = []; for (let k = 1; Buffer.byteLength(asOld([...base, spec(k)])) <= CAP; k++) base.push(spec(k))
const next = spec(base.length + 1)
const sameText = (a, b) => a.length === b.length && a.every((x, i) => x.memory === b[i].memory && x.id === b[i].id && JSON.stringify(x) === JSON.stringify(b[i]))

;(async () => {
  // 1. THE INCIDENT: the single file at ~4.18 MB, one more spec, the write refused.
  try {
    const { $, st } = fake(new Map([[`${D}/fold-specs.json`, asOld(base)]]))
    check(`setup: old file ${Buffer.byteLength(asOld(base))} bytes (< cap), +1 spec is ${Buffer.byteLength(asOld([...base, next]))} (> cap)`, Buffer.byteLength(asOld([...base, next])) > CAP)
    const loaded = await run.readSpecs($)
    check("the old single file loads (migration: old layout read)", sameText(loaded, base), loaded.length)
    let err = null
    try { await run.fold($, loaded, next) } catch (e) { err = e }
    check("the fold's write of a spec list over 4 MiB is NOT refused", !err, err)
    const after = err ? [] : await run.readSpecs($)
    check("…and every memory reads back byte for byte (old ones + the new one)", sameText(after, [...base, next]), `${after.length} of ${base.length + 1}`)
    const idx = st.files.get(`${D}/fold-specs.json`)
    check("…the index replaced the old file and is small", !!idx && Buffer.byteLength(idx) < 16384 && !Array.isArray(JSON.parse(idx)), idx && idx.slice(0, 80))
    const shardFiles = [...st.files.keys()].filter((p) => /fold-specs-\d{3}\.[ab]\.json$/.test(p))
    check(`…in ${shardFiles.length} shards, each well under the cap (≤ 1.25 MiB)`, shardFiles.length >= 4 && shardFiles.every((p) => Buffer.byteLength(st.files.get(p)) <= 1.25 * 1048576), shardFiles.map((p) => Buffer.byteLength(st.files.get(p))))
  } catch (e) { check("section 1 ran to the end", false, e?.message ?? e) }
  // 2. growth: a sealed shard is never rewritten; a list far past the cap still reads whole
  try {
    const { $, st } = fake()
    let specs = []
    for (let k = 1; k <= 450; k++) { const s = spec(k); await run.fold($, specs, s); specs = [...specs, s] }
    const got = await run.readSpecs($)
    const total = Buffer.byteLength(asOld(specs))
    check(`450 specs (${(total / 1048576).toFixed(1)} MiB as one file) read back whole`, sameText(got, specs), got.length)
    st.writes.length = 0
    const s = spec(451); await run.fold($, specs, s); specs = [...specs, s]
    // + `fold-specs.next.json`, the exact index text being committed (the torn-index recovery, test/unreadable-not-empty.cjs F2)
    check("one more fold writes the last shard, .next and the index, nothing else", st.writes.length === 3 && /fold-specs-\d{3}\.[ab]\.json$/.test(st.writes[0]) && st.writes[1].endsWith("/fold-specs.next.json") && st.writes.at(-1).endsWith("/fold-specs.json"), st.writes)
    // 3. a crash between the shard write and the index write leaves the previous list, intact
    const before = await run.readSpecs($)
    st.failOn = "/fold-specs.json"
    let err = null; try { await run.fold($, specs, spec(452)) } catch (e) { err = e }
    st.failOn = null
    const now = await run.readSpecs($)
    check("a write that dies before its index lands leaves the previous list readable, unchanged", !!err && sameText(now, before), now.length)
    // …and the next fold after it is clean (the dead write's shard slot is just overwritten)
    await run.fold($, now, spec(452))
    check("…and the next fold lands on top of it", sameText(await run.readSpecs($), [...now, spec(452)]))
    // 4. a missing or mismatched shard is an ERROR, never [] (a fold written over [] keeps one memory)
    const idx = JSON.parse(st.files.get(`${D}/fold-specs.json`))
    const victim = `${D}/${idx.shards[1].file}`, keep = st.files.get(victim)
    st.files.delete(victim)
    let e1 = null; try { await run.readSpecs($) } catch (e) { e1 = e }
    check("a missing shard throws (not an empty or partial list)", !!e1, e1)
    st.files.set(victim, JSON.stringify(JSON.parse(keep).slice(1), null, 1))
    let e2 = null; try { await run.readSpecs($) } catch (e) { e2 = e }
    check("a shard that doesn't match its index entry throws", !!e2, e2)
    st.files.set(victim, keep)
  } catch (e) { check("section 2 ran to the end", false, e?.message ?? e) }
  // 5. an existing file that can't be read (an old single file past the cap) is an error, not "no specs"
  try {
    const { $ } = fake(new Map([[`${D}/fold-specs.json`, asOld([...base, next, spec(9999)])]]))
    let got = null, err = null
    try { got = await run.readSpecs($) } catch (e) { err = e }
    check("an unreadable fold-specs.json throws instead of reading as []", !!err, got && `got ${got.length} specs`)
    const { $: $2 } = fake()
    check("no fold-specs.json at all reads as [] (a fresh session)", (await run.readSpecs($2)).length === 0)
  } catch (e) { check("section 5 ran to the end", false, e?.message ?? e) }
  // 6. merges: the same cap, the same layout
  try {
    const { $ } = fake(new Map([[`${D}/fold-merges.json`, asOld(Array.from({ length: 30 }, (_, k) => merge(k)))]]))
    let merges = await run.readMerges($)
    check("old single fold-merges.json loads", merges.length === 30)
    for (let k = 30; k < 230; k++) { const m = merge(k); await run.level($, merges, m); merges = [...merges, m] }
    const got = await run.readMerges($)
    check(`230 merges (${(Buffer.byteLength(asOld(merges)) / 1048576).toFixed(1)} MiB as one file) written and read back whole`, sameText(got, merges), got.length)
  } catch (e) { check("section 6 ran to the end", false, e?.message ?? e) }
  // 7. the archive step (a compaction ran): both lists are copied whole, then emptied
  try {
    const arch = lineHas(`for (const f of ["fold-specs", "fold-merges"])`).trim()
    const reset = lineHas("await writeSpecs($, []);").trim()
    check("archive + reset lines found", !!arch && !!reset, arch)
    const { $, st } = fake()
    let specs = []; for (let k = 1; k <= 420; k++) specs.push(spec(k))
    await mk("await writeSpecs($, specs)")($, specs)
    const merges = [merge(1), merge(2)]; await mk("await writeMerges($, merges)")($, null, null, merges)
    const at = "2026-11-24T23-00-00-000Z", d = D
    await new Function("$", "d", "at", `${env}\nreturn (async () => { ${arch}\n${reset} })()`)($, d, at)
    const a = await mk(`return await readList($, ${JSON.stringify(D)}, "fold-specs.json.archived-${at}")`)($)
    check("archived specs read back whole (past the cap)", sameText(a, specs), a.length)
    const am = await mk(`return await readList($, ${JSON.stringify(D)}, "fold-merges.json.archived-${at}")`)($)
    check("archived merges read back whole", sameText(am, merges))
    check("live specs and merges are empty after the reset", (await run.readSpecs($)).length === 0 && (await run.readMerges($)).length === 0)
    const names = [...st.files.keys()].map((p) => p.slice(D.length + 1))
    check("archive shards don't match the ledger's fold-specs.json.archived-* glob", names.filter((n) => n.startsWith("fold-specs.json.archived-")).length === 1, names.filter((n) => n.startsWith("fold-specs.json.archived-")))
    // a fold after the reset must not clobber the archive's shards
    await run.fold($, [], spec(500))
    const a2 = await mk(`return await readList($, ${JSON.stringify(D)}, "fold-specs.json.archived-${at}")`)($)
    check("a fold after the reset leaves the archive intact", sameText(a2, specs))
  } catch (e) { check("section 7 ran to the end", false, e?.message ?? e) }
  console.log(fails ? `${fails} FAILED, ${passes} passed` : `ALL GREEN (${passes})`); process.exit(fails ? 1 : 0)
})().catch((e) => { console.log("FAIL threw: " + (e?.stack ?? e)); process.exit(1) })
