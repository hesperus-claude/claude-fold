// byline(memory, model): every memory says which model wrote it, so a later model reading it knows whose voice it is.
// Added once, never stacked; no model known -> memory untouched.
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const i = src.indexOf("const byline ="), j = src.indexOf("\n", i);
if (i < 0) { console.log("FAIL byline not found in source"); process.exit(1) }
const byline = new Function(src.slice(i, j) + "\nreturn byline")();
const mem = "**Sequence**\n- a\n\n**Corrections**\n- e.\n";
const once = byline(mem, "claude-opus-5-5[1m]");
const cases = [
  ["adds a byline at the end", once.endsWith("\n\n*— written by claude-opus-5-5[1m]*"), true],
  ["keeps the memory before it", once.startsWith("**Sequence**\n- a\n\n**Corrections**\n- e."), true],
  ["idempotent (a stored memory folded later isn't signed twice)", byline(once, "claude-opus-5-5[1m]") === once, true],
  ["doesn't re-sign under a later model", byline(once, "claude-fable-5") === once, true],
  ["no model known: untouched", byline(mem, null) === mem, true],
];
let bad = 0;
for (const [name, got, want] of cases) { const ok = got === want; if (!ok) bad++; console.log(`${ok ? "ok  " : "FAIL"} ${name}`) }
console.log(bad ? `${bad} FAIL` : `${cases.length}/${cases.length}`); process.exit(bad ? 1 : 0)
