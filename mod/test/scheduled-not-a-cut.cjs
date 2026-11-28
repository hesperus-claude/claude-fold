// A scheduled slot's prompt is never a cut. A memory anchored on a scheduled prompt inside a paste of several slot
// prompts can never apply: the harness re-delivers that text, the tap finds no unique match, and everything after the
// previous memory goes out raw. Same class as [channel-nudge].
const fs = require("fs"); const src = fs.readFileSync(process.argv[2], "utf8");
const lift = (start, endMark) => { const i = src.indexOf(start); if (i < 0) throw new Error("missing " + start); return src.slice(i, src.indexOf(endMark, i) + endMark.length) };
const code = [lift("const est =", "\n"), lift("const RECALL_Q", "\n"), lift("const isRecallQ", "\n"), lift("const SUMMARY", "\n"), lift("const NOT_A_PROMPT", "\n"),
  lift("const plainUser", "\n"), lift("const humanPart", "\n"), lift("const isSummaryRow", "\n"), lift("function plan(", "\n}\n"), lift("function closedAt(", "\n}\n")].join("\n");
const { plan } = new Function(code + "\nreturn { plan }")();
const row = (role, text, chars = 400) => ({ role, text: text.padEnd(chars, "."), toolUses: [], toolResults: [] });
const tail = () => { const t = []; for (let k = 0; k < 12; k++) t.push(row("assistant", `tail reply ${k}`)); return t };
const res = []; const check = (name, got, want) => { res.push(got === want); console.log(got === want ? "PASS" : "FAIL", name, "got", got, "want", want) };
const slot = (s) => [row("user", "Anything else"), row("assistant", "r", 200_000), row("user", s), row("assistant", "r", 200_000), row("user", "A real prompt"), row("assistant", "r"), ...tail()];
check("THE REGRESSION: a pasted [scheduled:] slot prompt is passed over", plan(slot('\n\n<pasted_content id="9828">\n[scheduled:practice 2026-01-01] Practice session'), 1000, 1, 0, () => true, 150_000, 40_000).cut, 4);
check("a bare [scheduled:] slot prompt is passed over", plan(slot("[scheduled:daily 2026-01-01] Daily session"), 1000, 1, 0, () => true, 150_000, 40_000).cut, 4);
check("control: an ordinary prompt there is still the cut", plan(slot("Hey, what do you think"), 1000, 1, 0, () => true, 150_000, 40_000).cut, 2);
console.log(`[scheduled-not-a-cut] ${res.filter(Boolean).length} passed, ${res.filter((x) => !x).length} failed`); process.exit(res.every(Boolean) ? 0 : 1);
