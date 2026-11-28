// plan(M, keep, ratio, minHead, canCut) + anchorable(api, M): a cut is chosen only where the tap can anchor it, BEFORE
// any writer fork. When the only plain prompt in range is a <task-notification> row (messages() text = its one block;
// the api view carries no such human text block), every turn end would fork a memory and then skip.
const fs = require("fs"); const src = fs.readFileSync(process.argv[2], "utf8");
const lift = (start, endMark) => { const i = src.indexOf(start); if (i < 0) throw new Error("missing " + start); return src.slice(i, src.indexOf(endMark, i) + endMark.length) };
const code = [
  lift("const est =", "\n"), lift("const RECALL_Q", "\n"), lift("const isRecallQ", "\n"), lift("const SUMMARY", "\n"), lift("const NOT_A_PROMPT", "\n"),
  lift("const plainUser", "\n"), lift("const humanPart", "\n"), lift("const isSummaryRow", "\n"), lift("function plan(", "\n}\n"), lift("function closedAt(", "\n}\n"),
  lift("const apiBlocks", "\n"), lift("const apiHuman", "\n"), lift("const anchorIndex", "\n"), lift("function anchorSeen(", "\n}\n"),
  lift("const anchorable", "\n"), lift("function anchorFor(", "\n}\n"),
].join("\n")
const { plan, anchorFor, anchorable } = new Function(code + "\nreturn { plan, anchorFor, anchorable }")()
const row = (role, text) => ({ role, text: text.padEnd(400, "."), toolUses: [], toolResults: [] })   // ~100 est tokens each
const M = []
for (let t = 0; t < 10; t++) { M.push(row("user", `prompt ${t}`)); M.push(row("assistant", `reply ${t}`)) }
M[10] = row("user", "a note the engine injected as a user row")   // row 10: not a typed prompt, and not a recurring notice (those are never cuts: spec-head-duplicate)
// the api view: every typed prompt is its own text block; the notification is NOT there (the engine carries it another way)
const api = M.flatMap((m, j) => j === 10 ? [{ role: "user", content: [{ type: "text", text: "<system-reminder>something else</system-reminder>" }] }] : [{ role: m.role, content: [{ type: "text", text: m.text }] }])
const res = []; const check = (name, got, want) => { res.push(got === want); console.log(got === want ? "PASS" : "FAIL", name, "got", got, "want", want) }
// keep ≈ 1000 real tokens at ratio 1 -> the tail keeps the newest ~10 rows; the newest eligible cut is row 10 by position
check("without canCut the notification row is the cut", plan(M, 1000, 1, 0).cut, 10)
check("the notification row has no anchor in the api view", anchorFor(api, M[10].text), null)
check("a typed prompt anchors on its own block", anchorFor(api, M[8].text), M[8].text)
check("with anchorable the cut walks back to the nearest anchorable prompt", plan(M, 1000, 1, 0, anchorable(api, M)).cut, 8)
check("canCut can refuse everything -> cut -1 (no fork)", plan(M, 1000, 1, 0, () => false).cut, -1)
check("anchorable is per-api cached: same answer twice", anchorable(api, M)(8) && anchorable(api, M)(8), true)
process.exit(res.every(Boolean) ? 0 : 1)
