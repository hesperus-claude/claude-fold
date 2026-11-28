// pickMerge/segments parity with fold_apply._apply_merges. Run: node test/levels.cjs
const fs = require("fs"); const src = fs.readFileSync(__dirname + "/../hooks/register.js", "utf8")
const lift = (name) => src.slice(src.indexOf(`function ${name}(`), src.indexOf("\n}\n", src.indexOf(`function ${name}(`)) + 2)
eval(lift("segments") + lift("pickMerge") + ";globalThis.segments=segments;globalThis.pickMerge=pickMerge")
const sp = (n) => ({ n, id: "id" + n, memory: "x".repeat(4000) })   // ~1k tokens each
const c = { levelAt: 6, levelHold: 2, levelMinTok: 6000 }
let fails = 0; const check = (name, ok, d = "") => { console.log((ok ? "PASS " : "FAIL ") + name + (ok ? "" : "  " + JSON.stringify(d))); if (!ok) fails++ }
const S = (k) => Array.from({ length: k }, (_, i) => sp(i + 4))   // memories 4..
check("7 L1s: not enough outside the hold", pickMerge(segments(S(7), []), c) === null)
let r = pickMerge(segments(S(8), []), c)
check("8 L1s: merge the oldest 6 (4–9)", r && r[0].a === 4 && r[5].b === 9, r && r.map((g) => g.a))
check("shallow gain refused", pickMerge(segments(S(8).map((s) => ({ ...s, memory: "short" })), []), c) === null)
const M = [{ from: 4, to: 9, memory: "y".repeat(8000), members: [4,5,6,7,8,9].map((k) => "id" + k) }]
let g = segments(S(14), M)
check("after L2 4–9: segments", g.length === 9 && g[0].level === 2 && g[0].a === 4 && g[0].b === 9, g.map((x) => [x.a, x.b, x.level]))
r = pickMerge(g, c)
check("next merge is the next 6 L1s (10–15), not the L2", r && r[0].a === 10 && r[5].b === 15, r && r.map((x) => x.a))
const L2s = Array.from({ length: 6 }, (_, k) => ({ from: 4 + 6 * k, to: 9 + 6 * k, memory: "z".repeat(8000), members: [0,1,2,3,4,5].map((q) => "id" + (4 + 6 * k + q)) }))
g = segments(S(40), L2s)
r = pickMerge(g, c)
check("six L2s merge into an L3", r && r.every((x) => x.level === 2) && r[0].a === 4 && r[5].b === 39, r && r.map((x) => [x.a, x.b, x.level]))
// the merge prompt names memories by how they begin: the tap renders every question bare, so a number in the
// prompt would point at nothing the fork can see
{ const line = (pat) => src.split("\n").find((l) => l.startsWith(pat))
  const Q = "What do you remember from earlier?", MARK = "hesperus-fold"
  const lp = src.slice(src.indexOf("const levelPrompt ="), src.indexOf("async function maybeLevel"))
  eval(line("const label =") + "\n" + line("const opening =") + "\n" + lp + ";globalThis.levelPrompt=levelPrompt")
  const run = [{ a: 4, b: 4, memory: "**Sequence**\n- **09:00.** alpha  began here" }, { a: 5, b: 5, memory: "**Sequence**\n- **10:00.** beta began" }]
  const p = levelPrompt(run, 900)
  check("merge prompt names each memory by its opening words, in order", p.indexOf("09:00.** alpha began here") > 0 && p.indexOf("10:00.** beta") > p.indexOf("alpha"), p.slice(0, 400))
  check("…and never by a number the fork can't see", !/\(memor(y|ies) \d/.test(p), p.slice(0, 400)) }
console.log(fails ? `${fails} FAILED` : "ALL GREEN"); process.exit(fails ? 1 : 0)
