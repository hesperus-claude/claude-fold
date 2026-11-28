// The anchor reached in the keep tail can be a fine cut by itself (minFold ≤ it ≤ maxFold). The shape: an evening of
// channel messages (isMeta) leaves one 25k sliver anchor, then a terminal prompt at ~150k, inside the keep tail; the
// slicer only weighs rows BEFORE the cut, finds the sliver "under the cap" and takes it: "not yet" until the row window
// shifts the head and pushes the stretch past the cap.
const fs = require("fs"); const src = fs.readFileSync(process.argv[2], "utf8");
const lift = (start, endMark) => { const i = src.indexOf(start); if (i < 0) throw new Error("missing " + start); return src.slice(i, src.indexOf(endMark, i) + endMark.length) };
const code = [lift("const est =", "\n"), lift("const RECALL_Q", "\n"), lift("const isRecallQ", "\n"), lift("const SUMMARY", "\n"), lift("const NOT_A_PROMPT", "\n"),
  lift("const plainUser", "\n"), lift("const humanPart", "\n"), lift("const isSummaryRow", "\n"), lift("function plan(", "\n}\n"), lift("function closedAt(", "\n}\n")].join("\n");
const { plan } = new Function(code + "\nreturn { plan }")();
const row = (role, text, chars = 400) => ({ role, text: text.padEnd(chars, "."), toolUses: [], toolResults: [] });   // est = chars/4
const res = []; const check = (name, got, want) => { res.push(got === want); console.log(got === want ? "PASS" : "FAIL", name, "got", got, "want", want) };
// ratio 1, keep 50k, minFold 100k, maxFold 150k
// 0 head | 1 r | 2 sliver prompt | 3 a channel evening ~120k | 4 a terminal prompt (inside keep) | 5 ~40k after it
const M = [row("user", "head prompt"), row("assistant", "r", 4_000), row("user", "sliver"), row("assistant", "channel evening", 480_000),
  row("user", "Back at the terminal now"), row("assistant", "the rest of the evening", 160_000)];
const p = plan(M, 50_000, 1, 0, () => true, 150_000, 100_000);
check("THE REGRESSION: the cut is the keep-tail anchor (row 4), not the sliver (row 2)", p.cut, 4);
check("…and foldReal is between minFold and maxFold", p.foldReal >= 100_000 && p.foldReal <= 150_000, true);
// control: over the cap, the existing outer-cut rule still applies
const M2 = [row("user", "h"), row("assistant", "r", 4_000), row("user", "s"), row("assistant", "e", 800_000), row("user", "t"), row("assistant", "b", 160_000)];
check("control: over the cap still takes the outer cut", plan(M2, 50_000, 1, 0, () => true, 150_000, 100_000).cut, 4);
console.log(`[keep-anchor-under-cap] ${res.filter(Boolean).length} passed, ${res.filter((x) => !x).length} failed`); process.exit(res.every(Boolean) ? 0 : 1);
