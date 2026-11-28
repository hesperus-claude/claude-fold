// plan() must reach into the keep tail when the only anchor that carries a real fold sits there. The shape: after the
// head, one small sliver prompt, then a long stretch with no anchorable prompt (channel messages and task-notifications),
// then the next terminal prompt, which has drifted INSIDE the keep tail. The outer loop never sees it and the sliver
// fails minFold forever; a forced /fold plans the same.
const fs = require("fs"); const src = fs.readFileSync(process.argv[2], "utf8");
const lift = (start, endMark) => { const i = src.indexOf(start); if (i < 0) throw new Error("missing " + start); return src.slice(i, src.indexOf(endMark, i) + endMark.length) };
const code = [lift("const est =", "\n"), lift("const RECALL_Q", "\n"), lift("const isRecallQ", "\n"), lift("const SUMMARY", "\n"), lift("const NOT_A_PROMPT", "\n"),
  lift("const plainUser", "\n"), lift("const humanPart", "\n"), lift("const isSummaryRow", "\n"), lift("function plan(", "\n}\n"), lift("function closedAt(", "\n}\n")].join("\n");
const { plan } = new Function(code + "\nreturn { plan }")();
const row = (role, text, chars = 400) => ({ role, text: text.padEnd(chars, "."), toolUses: [], toolResults: [] });   // est = chars/4
const res = []; const check = (name, got, want) => { res.push(got === want); console.log(got === want ? "PASS" : "FAIL", name, "got", got, "want", want) };
// ratio 1, keep 20k est, minFold 40k, maxFold 150k
// 0 head prompt | 1 r | 2 sliver prompt | 3 a 500k stretch | 4 <task-notification> | 5 r | 6 "Keep going" (inside keep) | 7 r 40k (the keep tail)
const M = [row("user", "head prompt"), row("assistant", "r", 4_000), row("user", "sliver prompt"), row("assistant", "long stretch", 2_000_000),
  row("user", "<task-notification>x</task-notification>"), row("assistant", "r"), row("user", "Keep going"), row("assistant", "tail", 40_000)];
const canCut = (j) => !/^<task-notification>/.test(M[j].text)
const p = plan(M, 20_000, 1, 0, canCut, 150_000, 40_000);
check("THE REGRESSION: the cut is the anchor inside the keep tail (row 6), not the 1k sliver (row 2)", p.cut, 6);
check("…and foldReal clears minFold", p.foldReal >= 40_000, true);
// controls
const M2 = [row("user", "A"), row("assistant", "r", 4_000), row("user", "B"), row("assistant", "r", 400_000), row("user", "C"), row("assistant", "r", 400_000)];
// this once wanted 2 (a sliver that can never pass minFold), which pinned the under-cap bug; C at ~101k is the cut
check("control: a clean cut under the cap beats a sliver", plan(M2, 20_000, 1, 0, () => true, 150_000, 40_000).cut, 4);
const M3 = [row("user", "A"), row("assistant", "r", 4_000), row("user", "B"), row("assistant", "r", 40_000), row("user", "C"), row("assistant", "r", 80_000)];
check("control: nothing worth folding even with the tail's anchor → stays small (caller skips)", plan(M3, 20_000, 1, 0, () => true, 150_000, 40_000).foldReal < 40_000, true);
console.log(`[anchor-in-keep] ${res.filter(Boolean).length} passed, ${res.filter((x) => !x).length} failed`); process.exit(res.every(Boolean) ? 0 : 1);
