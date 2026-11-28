// memoryComplete(text): a fold memory is accepted only if it is whole. Legacy five-section memories need all five
// sections, in order; a writer once came back with the first section only, cut mid-sentence, and was folded in.
// The fixtures are synthetic memories in both formats (fixtures/README.md).
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const i = src.indexOf("const SECTIONS ="), j = src.indexOf("\n}\n", src.indexOf("function memoryComplete")) + 2;
if (i < 0 || j < 2) { console.log("FAIL memoryComplete not found in source"); process.exit(1) }
const memoryComplete = new Function(src.slice(i, j) + "\nreturn memoryComplete")();
const real = (n) => JSON.parse(fs.readFileSync(`${__dirname}/fixtures/${typeof n === "number" ? "mem" + n : n}.json`, "utf8"));
const full = "**Sequence**\n- a\n\n**Said to me**\n- b\n\n**What I did and why**\n- c\n\n**Open**\n- d\n\n**Corrections**\n- e.";
const cases = [
  ["sectioned memory 4", real(4), true], ["sectioned memory 5", real(5), true], ["sectioned memory 6", real(6), true],
  ["sectioned memory 7 (truncated)", real(7), false],
  ["synthetic full", full, true],
  ["inline headings", "**Sequence**: a.\n**Said to me**: b.\n**What I did and why**: c.\n**Open**: d.\n**Corrections**: e.", true],
  ["## headings", "## Sequence\na\n## Said to me\nb\n## What I did and why\nc\n## Open\nd\n## Corrections\ne", true],
  ["missing Corrections", full.slice(0, full.indexOf("**Corrections**")), false],
  ["Corrections heading but empty body (cut right after it)", full.slice(0, full.indexOf("**Corrections**") + 16), false],
  ["out of order", "**Open**\nd\n**Sequence**\na\n**Said to me**\nb\n**What I did and why**\nc\n**Corrections**\ne", false],
  ["empty inline Corrections", "**Sequence**: a.\n**Said to me**: b.\n**What I did and why**: c.\n**Open**: d.\n**Corrections**:", false],
  ["'Opening thoughts' is not Open", "## Sequence\na\n## Said to me\nb\n## What I did and why\nc\n## Opening thoughts\nd\n## Corrections\ne", false],
  ["Corrections (none) heading is legit", full.replace("**Corrections**", "**Corrections (none)**"), true],
  // prose memories: whole ones pass, a cut one fails
  ["prose memory (a)", real("prose-cafe"), true], ["prose memory (b)", real("prose-work"), true],
  ["prose cut mid-sentence", real("prose-work").slice(0, 3000), false],
  ["prose cut mid-word", real("prose-cafe").slice(0, 4321), false],
  ["words in prose only", "Sequence of events, said to me, what I did and why, open questions, corrections: none.", false],
];
const floor = [
  ["sectioned memory 4 vs 2500-word target", real(4), 2500, true], ["sectioned memory 5 vs 2500-word target", real(5), 2500, true],
  ["sectioned memory 6 vs 2500-word target", real(6), 2500, true],
  ["structurally whole but 400 chars vs 2500-word target", full + " ".repeat(300), 2500, false],
  ["whole prose memory, ~9,950 chars vs 7,500-word target", (() => { const x = real("prose-work").repeat(2).slice(0, 9960); return x.slice(0, x.lastIndexOf(".") + 1) })(), 7500, true],
  ["prose 1,000 chars vs 7,500-word target", real("prose-work").slice(0,1000).replace(/\S*$/, "end."), 7500, false],
  ["small fold: 400 chars vs 120-word target", full + "x".repeat(300), 120, true],
];
for (const [name, m, w, want] of floor) cases.push([name, m, want, w]);
let bad = 0;
for (const [name, m, want, w] of cases) { const got = memoryComplete(m, w); if (got !== want) bad++; console.log(got === want ? "PASS" : "FAIL", name, "got", got, "want", want) }
process.exit(bad ? 1 : 0)
