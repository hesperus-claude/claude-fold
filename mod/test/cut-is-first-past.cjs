// plan()'s maxFold slicing must count the outer cut itself as "the first past minFold". The shape: after the head, a
// 1.5k sliver prompt, then ~590k with no anchorable prompt (channel messages are isMeta rows that never reach
// messages(); task-notifications don't anchor), then a terminal prompt — the first loop's cut. The slicer looks only
// at j < cut, so firstPast stayed -1 and it fell back to the sliver.
const fs = require("fs"); const src = fs.readFileSync(process.argv[2], "utf8");
const lift = (start, endMark) => { const i = src.indexOf(start); if (i < 0) throw new Error("missing " + start); return src.slice(i, src.indexOf(endMark, i) + endMark.length) };
const code = [lift("const est =", "\n"), lift("const RECALL_Q", "\n"), lift("const isRecallQ", "\n"), lift("const SUMMARY", "\n"), lift("const NOT_A_PROMPT", "\n"),
  lift("const plainUser", "\n"), lift("const humanPart", "\n"), lift("const isSummaryRow", "\n"), lift("function plan(", "\n}\n"), lift("function closedAt(", "\n}\n")].join("\n");
const { plan } = new Function(code + "\nreturn { plan }")();
const row = (role, text, chars = 400) => ({ role, text: text.padEnd(chars, "."), toolUses: [], toolResults: [] });   // est = chars/4
const tail = () => { const t = []; for (let k = 0; k < 12; k++) { t.push(row("assistant", `tail reply ${k}`)) } return t };   // replies only: no later cut
const res = []; const check = (name, got, want) => { res.push(got === want); console.log(got === want ? "PASS" : "FAIL", name, "got", got, "want", want) };
// ratio 1, keep 1000, minFold 40k, maxFold 150k
// 0 head prompt | 1 reply 1.5k | 2 sliver prompt | 3 a 590k turn | 4 <task-notification> (not anchorable) | 5 r | 6 "Pinging you here" | 7 r | tail
const M = [row("user", "Anything else"), row("assistant", "r", 6_000), row("user", "Oh nice"), row("assistant", "long night", 2_360_000),
  row("user", "<task-notification>x</task-notification>"), row("assistant", "r"), row("user", "Pinging you here"), row("assistant", "r"), ...tail()];
const canCut = (j) => !/^<task-notification>/.test(M[j].text)
const p = plan(M, 1000, 1, 0, canCut, 150_000, 40_000);
check("THE REGRESSION: the cut is the outer cut (row 6), not the 1.5k sliver (row 2)", p.cut, 6);
check("…and foldReal clears minFold", p.foldReal >= 40_000, true);
// controls: the old rules hold
const M2 = [row("user", "A"), row("assistant", "r", 200_000), row("user", "B"), row("assistant", "r", 2_000_000), row("user", "C"), row("assistant", "r"), ...tail()];
check("control: a 50k clean cut under the cap (row 2) still beats the outer one", plan(M2, 1000, 1, 0, () => true, 150_000, 40_000).cut, 2);
const M3 = [row("user", "A"), row("assistant", "r", 6_000), row("user", "B"), row("assistant", "r", 60_000), row("user", "C"), row("assistant", "r"), ...tail()];
check("control: a whole stretch under minFold stays put (the caller's skip applies)", plan(M3, 1000, 1, 0, () => true, 150_000, 40_000).foldReal < 40_000, true);
console.log(`[cut-is-first-past] ${res.filter(Boolean).length} passed, ${res.filter((x) => !x).length} failed`); process.exit(res.every(Boolean) ? 0 : 1);
