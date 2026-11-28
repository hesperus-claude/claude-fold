// A native compaction's summary row is my OLDER MEMORY, not a stretch to fold: folded in at head 0, its writer (told to
// skip memory machinery) leaves it out, and everything the summary held is lost. plan() must keep it in the head;
// materialize must make it a recall pair so
// consolidation (recallHead counts pairs only) merges it like any memory.
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const lift = (start, endMark) => { const i = src.indexOf(start); if (i < 0) throw new Error("missing " + start); return src.slice(i, src.indexOf(endMark, i) + endMark.length) };
const opt = (start, endMark) => { try { return lift(start, endMark) } catch { return "" } };
const code = [lift('const Q = "', "\n"), lift("const SECTIONS =", "\n}\n"), lift("const RECALL_Q", "\n"), lift("const isRecallQ", "\n"), lift("const est =", "\n"),
  lift("const SUMMARY", "\n"), lift("const NOT_A_PROMPT", "\n"), lift("const plainUser", "\n"), lift("const humanPart", "\n"), opt("const isSummaryRow", "\n"),
  lift("function hashRows(", "\n}\n"), lift("function plan(", "\n}\n"), lift("function closedAt(", "\n}\n"),
  lift("function materializeRows(", "\n}\n"), lift("function recallHead(", "\n}\n"), lift("function consolidateRows(", "\n}\n")].join("\n");
const { plan, materializeRows, consolidateRows, hashRows, Q } = new Function(code + "\nreturn { plan, materializeRows, consolidateRows, hashRows, Q }")();
const row = (role, text) => ({ role, text, toolUses: [], toolResults: [] });
const full = (t) => `**Sequence**\n- ${t}\n**Said to me**\n- x\n**What I did and why**\n- y\n**Open**\n- z\n**Corrections**\n- ${t} c.`;
const SUM = "This session is being continued from a previous conversation that ran out of context. The summary below covers the earlier portion.\n\nThe earlier work is summarised here. " + "x".repeat(4000);
const res = []; const check = (name, cond, d = "") => { res.push(!!cond); console.log(cond ? "PASS" : "FAIL", name, d) };
const M = [row("user", SUM)]; for (let t = 0; t < 40; t++) { M.push(row("user", `prompt ${t} ` + "y".repeat(2000))); M.push(row("assistant", `reply ${t} ` + "z".repeat(2000))) }
let p = plan(M, 20000, 1);
check("plan: the summary row is head, not folded (head >= 1)", p.head >= 1, JSON.stringify(p));
check("plan: the fold starts at the first real prompt", (M[p.head]?.text ?? "").startsWith("prompt 0"), (M[p.head]?.text ?? "").slice(0, 20));
check("plan: still folds something", p.cut > p.head);
const M2 = [row("user", `${Q} (memory 1)`), row("assistant", full("m1")), row("user", SUM), ...M.slice(1)];
p = plan(M2, 20000, 1);
check("plan: recall pair + summary are both head (head = 3)", p.head === 3, JSON.stringify(p));
check("control: no summary -> head 0", plan(M.slice(1), 20000, 1).head === 0);
// After a native compaction the verbatim tail can begin with an assistant row (tool_use, tool_result), so head would
// land on an assistant row; the first fold's start anchor must be a human row. The head advances to the first plain
// prompt (one the caller's canCut accepts, as the cut does).
const M3 = [row("user", SUM), row("assistant", "my reply " + "z".repeat(300)), { role: "user", text: "", toolUses: [], toolResults: [{ id: "t1" }] }, ...M.slice(1)];
p = plan(M3, 20000, 1);
check("plan: after a summary followed by my own reply, head is the first PROMPT, never an assistant row", M3[p.head]?.role === "user" && (M3[p.head].text ?? "").startsWith("prompt 0"), JSON.stringify({ head: p.head, role: M3[p.head]?.role }));
p = plan(M3, 20000, 1, 0, (j) => !(M3[j].text ?? "").startsWith("prompt 0"));
check("plan: …and past a first prompt the caller can't anchor (canCut false) to the next one", (M3[p.head]?.text ?? "").startsWith("prompt 1"), (M3[p.head]?.text ?? "").slice(0, 12));
const spec = (n, head, cut) => ({ n, head, cutRow: cut, rowsHash: hashRows(M.slice(head, cut)), memory: full(`m${n}`) });
const r = materializeRows(M, [spec(1, 1, 21)], []);
check("materialize: out produced", !!r.out, r.why ?? "");
check("materialize: the summary became a recall pair at the head", r.out && r.out[0].role === "user" && /^What do you remember from earlier\? \(memory \d+\)$/.test(r.out[0].text) && r.out[1].role === "assistant" && r.out[1].text.includes("The earlier work is summarised here"), r.out && r.out[0].text.slice(0, 50));
check("materialize: then the spec's pair", r.out && r.out[2].text === `${Q} (memory 1)` && r.out[3].text === full("m1"));
check("materialize: then the real tail", r.out && r.out[4] === M[21]);
check("consolidation: counts the summary as a memory (k = 2)", r.out && consolidateRows(r.out, 1, 0).k === 2);
check("consolidation: with keepRecent 0 it merges both (m = 2)", r.out && consolidateRows(r.out, 0, 0).m === 2);
process.exit(res.every(Boolean) ? 0 : 1);
// A far larger stretch than one memory can hold: maxFold slices it, the largest clean cut under the cap.
{ const big = [row("user", "p0 " + "a".repeat(3000))]; for (let t = 1; t < 60; t++) { big.push(row("assistant", "r " + "b".repeat(3000))); big.push(row("user", `p${t} ` + "a".repeat(3000))) }
  const whole = plan(big, 10000, 1), sliced = plan(big, 10000, 1, 0, () => true, 20000)
  check("plan: with no cap the cut sits by the keep boundary", whole.foldReal > 60000, JSON.stringify(whole))
  check("plan: with maxFold the first slice is the largest clean cut under the cap", sliced.cut > 2 && sliced.foldReal <= 20000 && sliced.foldReal > 12000 && sliced.cut < whole.cut, JSON.stringify(sliced))
  const tight = plan(big, 10000, 1, 0, () => true, 100)
  check("plan: a cap smaller than the first clean cut still takes that cut (never nothing)", tight.cut === 2, JSON.stringify(tight)) }
