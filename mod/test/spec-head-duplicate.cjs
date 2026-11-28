// specHead(specs, M) when the last cut's text REPEATS (a "[channel-nudge] … workflow run failed" notice that arrives
// again: specHead returned M.length and nothing folded). The spec's
// cut.lastTool (a tool_use id, unique) names the true cut: the newest tool use before it. And plan never picks a
// self-repeating notice as a cut.
const fs = require("fs"); const src = fs.readFileSync(process.argv[2], "utf8");
const lift = (start, endMark) => { const i = src.indexOf(start); if (i < 0) throw new Error("missing " + start); return src.slice(i, src.indexOf(endMark, i) + endMark.length) };
const code = [lift("const est =", "\n"), lift("const RECALL_Q", "\n"), lift("const isRecallQ", "\n"), lift("const SUMMARY", "\n"), lift("const NOT_A_PROMPT", "\n"),
  lift("const plainUser", "\n"), lift("const humanPart", "\n"), lift("const isSummaryRow", "\n"), lift("function plan(", "\n}\n"), lift("function closedAt(", "\n}\n"),
  lift("const lastToolBefore", "\n"), lift("const specHead", "\n}\n")].join("\n")
const { plan, specHead } = new Function(code + "\nreturn { plan, specHead }")()
const row = (role, text, tu) => ({ role, text: text.padEnd(400, "."), toolUses: tu ? [{ tool_use_id: tu }] : [], toolResults: [] })
const res = []; const check = (name, got, want) => { res.push(got === want); console.log(got === want ? "PASS" : "FAIL", name, "got", got, "want", want) }
const NUDGE = "[channel-nudge] 1 new event(s) — latest: ? on CheckSuite: protocol-gate workflow run failed"
const M = [row("user", "prompt a"), row("assistant", "work", "toolu_A"), row("user", NUDGE), row("assistant", "more", "toolu_B"), row("user", NUDGE), row("assistant", "tail")]
const spec = { cut: { text: NUDGE.padEnd(400, ".").trim(), lastTool: "toolu_A" } }
check("the true cut is the occurrence whose newest tool use before it is the spec's lastTool", specHead([spec], M), 2)
check("a lastTool before neither occurrence → no guess (M.length)", specHead([{ cut: { text: spec.cut.text, lastTool: "toolu_Z" } }], M), M.length)
check("a unique text still resolves as before", specHead([{ cut: { text: "prompt a".padEnd(400, ".").trim(), lastTool: null } }], M), 0)
const P = []; for (let t = 0; t < 10; t++) { P.push(row("user", t === 5 ? NUDGE : `prompt ${t}`)); P.push(row("assistant", `reply ${t}`)) }
check("plan never cuts at a self-repeating notice (row 10 is the nudge; the cut walks back to the prompt at 8)", plan(P, 1000, 1, 0).cut, 8)
process.exit(res.every(Boolean) ? 0 : 1)
