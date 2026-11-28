// plan()'s maxFold slicing (register.js: "one memory covers at most maxFold"). The failure it pins: hours with no fold,
// every skip "only ~4k (need 40k)". The stretch after head had one tiny clean cut (4k),
// then a 150k span with NO eligible prompt inside it (double-fired scheduled prompts are byte-identical, so not
// unique; agent hand-backs don't anchor), then plenty of eligible prompts. The slicer took the last candidate under
// the cap — the 4k one — which then failed minFold; and since that choice never changes, nothing past it was ever
// reached. Rule pinned here: prefer the largest clean cut under the cap that is at least minFold; else the first
// candidate at or past minFold even over the cap (no better exists); else the largest under the cap (old behaviour).
const fs = require("fs"); const src = fs.readFileSync(process.argv[2], "utf8");
const lift = (start, endMark) => { const i = src.indexOf(start); if (i < 0) throw new Error("missing " + start); return src.slice(i, src.indexOf(endMark, i) + endMark.length) };
const code = [lift("const est =", "\n"), lift("const RECALL_Q", "\n"), lift("const isRecallQ", "\n"), lift("const SUMMARY", "\n"), lift("const NOT_A_PROMPT", "\n"),
  lift("const plainUser", "\n"), lift("const humanPart", "\n"), lift("const isSummaryRow", "\n"), lift("function plan(", "\n}\n"), lift("function closedAt(", "\n}\n")].join("\n");
const { plan } = new Function(code + "\nreturn { plan }")();
const row = (role, text, chars = 400) => ({ role, text: text.padEnd(chars, "."), toolUses: [], toolResults: [] });   // est = chars/4 = 100
// a recent tail big enough that the keep window (1000 real at ratio 1) ends well AFTER the rows under test
const tail = () => { const t = []; for (let k = 0; k < 12; k++) { t.push(row("user", `tail prompt ${k}`)); t.push(row("assistant", `tail reply ${k}`)) } return t };
const res = []; const check = (name, got, want) => { res.push(got === want); console.log(got === want ? "PASS" : "FAIL", name, "got", got, "want", want) };

// ratio 1 so est == real. keep 1000, minFold 40_000, maxFold 150_000.
// 0 prompt A | 1 reply 4k | 2 prompt B (the 4k sliver) | 3 one giant 160k turn | 4 "dup" | 5 r | 6 "dup" (not unique) | 7 r
// | 8 prompt C (the first eligible prompt past the giant turn) | 9 r | then the tail
const M = [row("user", "prompt A"), row("assistant", "reply", 16_000), row("user", "prompt B"), row("assistant", "giant", 640_000),
  row("user", "dup"), row("assistant", "r"), row("user", "dup"), row("assistant", "r"), row("user", "prompt C"), row("assistant", "r"), ...tail()];
const p = plan(M, 1000, 1, 0, () => true, 150_000, 40_000);
check("THE REGRESSION: the cut is prompt C (row 8): first at/past minFold, over the cap because no better exists", p.cut, 8);
check("…and it folds the giant turn", p.foldReal >= 160_000, true);
check("a caller passing no minFold still gets the old cap rule: the sliver at row 2", plan(M, 1000, 1, 0, () => true, 150_000).cut, 2);
// control: a big-enough clean cut under the cap is preferred over one past it
const M2 = [row("user", "prompt A"), row("assistant", "reply", 200_000), row("user", "prompt B"), row("assistant", "reply", 440_000), row("user", "prompt C"),
  row("assistant", "r"), ...tail()];
check("control: a 50k clean cut under the cap (row 2) beats the 160k one past it", plan(M2, 1000, 1, 0, () => true, 150_000, 40_000).cut, 2);
// control: nothing at/past minFold anywhere -> unchanged from before: the cap never binds, so the newest clean cut that
// leaves keep behind (row 18, a tail prompt) is the cut, and the caller's "only ~Nk" skip then applies. (18 is what the
// pre-fix code answers for this M3 too.)
const M3 = [row("user", "prompt A"), row("assistant", "reply", 16_000), row("user", "prompt B"), row("assistant", "r"), row("user", "prompt C"), row("assistant", "r"), ...tail()];
check("control: everything tiny -> the newest clean cut leaving keep behind (row 18), unchanged", plan(M3, 1000, 1, 0, () => true, 150_000, 40_000).cut, 18);
console.log(`[over-cap-slice] ${res.filter(Boolean).length} passed, ${res.filter((x) => !x).length} failed`); process.exit(res.every(Boolean) ? 0 : 1);
