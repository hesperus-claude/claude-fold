// The "did a compaction run?" guard (register.js, the specs-archived branch). It must not archive valid specs when
// nothing was compacted: not by counting api rows instead of entries, and not on a crash RESUME, when every anchor is
// still in the transcript. The branch is inline in a hook, so this test lifts the CONDITION and
// pins its truth table; the regression is the resume row.
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const line = src.split("\n").find((l) => l.includes("if (matched || (!has &&"));
if (!line) { console.log("FAIL guard line not found (did the branch move?)"); process.exit(1) }
// the condition as written, as a function of its four inputs
const cond = new Function("matched", "has", "sawAnchor", "compactedSince", "rawLen", "compactedPast",
  "return " + line.trim().replace(/^if \(/, "").replace(/\) \{$/, "").replace(/raw\.length/g, "rawLen"));
const res = [];
const check = (name, got, want) => { const ok = got === want; res.push(ok); console.log(ok ? "PASS" : "FAIL", name, ok ? "" : `(got ${got}, want ${want})`) };

// THE REGRESSION: a fresh process after a resume. Nothing compacted; the anchor is on disk but this process has
// not seen it yet; rawLen is small because the session is short (every session under 4096 entries looks like this).
check("resume, anchor never seen this process -> DO NOT archive", cond(false, false, false, false, 1382, false), false);
// the same shape once the anchor HAS been seen live and then goes missing: that is a real removal
check("anchor was seen, then vanished -> archive", cond(false, false, true, false, 1382), true);
// a compaction this process witnessed, after the anchor was established
check("compaction seen by this process -> archive", cond(false, false, true, true, 5000), true);
// materialized specs are archived regardless of anchors (they are in the transcript now)
check("materialized -> archive", cond(true, false, false, false, 1382), true);
// the ordinary healthy turn: anchor present
check("anchor present -> never archive", cond(false, true, true, true, 1382), false);
// a long session whose anchor aged out, before ever being seen: still not evidence
check("never-seen anchor in a full window -> DO NOT archive", cond(false, false, false, false, 9000, false), false);
// Claude Code's NATIVE compaction never sets compactedSince (only the mod's own materialize does); in a session far
// past 4000 entries whose anchor this process never saw, the specs would survive the compaction, specHead would find
// no anchor and return the END, and nothing would fold. compactedPast = the live
// context begins at a native summary and the specs' start anchor is nowhere in it: the anchor was compacted away.
check("native compaction, fresh process, long session -> archive", cond(false, false, false, false, 9000, true), true);
check("anchor present after a compaction -> never archive", cond(false, true, false, false, 9000, true), false);

console.log(res.every(Boolean) ? "\narchive-guard: all pass" : "\narchive-guard: FAILURES");
process.exit(res.every(Boolean) ? 0 : 1);
