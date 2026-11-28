// memoryGap(text, words): WHY a memory isn't whole (null when it is), so a writer failure says which check failed.
// A writer-failed record that keeps only the text's last 300 chars and no reason cannot be diagnosed: a memory can
// look whole and nobody can tell which section the check stopped at.
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const i = src.indexOf("const SECTIONS ="), j = src.indexOf("\n}\n", src.indexOf("function memoryComplete")) + 2;
let pass = 0, fail = 0; const ok = (n, c, d = "") => { if (c) pass++; else { fail++; console.log(`  FAIL ${n} ${d}`) } };
let memoryGap, memoryComplete;
try { [memoryGap, memoryComplete] = new Function(src.slice(i, j) + "\nreturn [memoryGap, memoryComplete]")() } catch (e) { console.log("FAIL memoryGap not found: " + e.message); process.exit(1) }
const full = "**Sequence**\n- a\n\n**Said to me**\n- b\n\n**What I did and why**\n- c\n\n**Open**\n- d\n\n**Corrections**\n- e.";
ok("whole memory: no gap", memoryGap(full) === null, memoryGap(full));
ok("missing Open names Open", /Open/.test(memoryGap(full.replace("**Open**", "**Loose ends**")) || ""), memoryGap(full.replace("**Open**", "**Loose ends**")));
ok("empty Corrections body is named", /Corrections/.test(memoryGap(full.slice(0, full.indexOf("**Corrections**") + 16)) || ""));
ok("length floor is named", /short|floor/.test(memoryGap(full, 2500) || ""), memoryGap(full, 2500));
ok("memoryComplete agrees", memoryComplete(full) === true && memoryComplete(full, 2500) === false);
// every failure site records the diagnosis, not a 300-char tail
const sites = src.split("\n").filter((l) => /verdict: "(writer|level)-failed"|didn't come back whole/.test(l));
ok("four failure sites found", sites.length === 4, String(sites.length));
ok("every failure site records failInfo", sites.every((l) => l.includes("failInfo(r,")), sites.filter((l) => !l.includes("failInfo(r,")).map((l) => l.trim().slice(0, 60)).join(" | "));
ok("no site keeps only a 300-char tail", !src.includes("r?.text?.slice(-300)"));
// pass() spreads extra LAST, so failInfo's `reason` would overwrite the fold trigger (size/idle/command)
const site4 = src.split("\n").find((l) => l.includes("didn't come back whole")) ?? "";
ok("site 4 keeps the trigger: failInfo's reason goes to reason2", /reason:\s*reason2/.test(site4) && !/\{\s*\.\.\.failInfo\(/.test(site4), site4.trim().slice(0, 120));
console.log(`${pass} passed, ${fail} failed`); process.exit(fail ? 1 : 0);
