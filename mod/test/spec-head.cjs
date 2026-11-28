// specHead(specs, M): where the next fold starts. By CONTENT (the last spec's cut prompt), not its absolute row index:
// messages() is the newest 4096 entries, so past that the indices shift. Unknown -> M.length (fold nothing).
const fs = require("fs"); const src = fs.readFileSync(process.argv[2], "utf8");
const lift = (start, endMark) => { const i = src.indexOf(start); if (i < 0) throw new Error("missing " + start); return src.slice(i, src.indexOf(endMark, i) + endMark.length) };
const code = [lift("const SUMMARY", "\n"), lift("const NOT_A_PROMPT", "\n"), lift("const plainUser", "\n"), lift("const specHead", "\n}\n"), lift("const nextN", "\n")].join("\n");
const { specHead, nextN } = new Function(code + "\nreturn { specHead, nextN }")();
const row = (role, text) => ({ role, text, toolUses: [], toolResults: [] });
const M = []; for (let t = 0; t < 20; t++) { M.push(row("user", `prompt ${t}`)); M.push(row("assistant", `reply ${t}`)) }
const spec = (n, cutRow, text) => ({ n, cutRow, cut: { text } });
const res = []; const check = (name, got, want) => { res.push(got === want); console.log(got === want ? "PASS" : "FAIL", name, "got", got, "want", want) };
check("no specs -> 0", specHead([], M), 0);
check("content at its recorded row", specHead([spec(4, 10, "prompt 5")], M), 10);
check("window shifted by 6: found by content, not stale cutRow", specHead([spec(4, 16, "prompt 5")], M), 10);
check("cut text gone -> fold nothing", specHead([spec(4, 10, "prompt 99")], M), M.length);
check("cut text repeated -> fold nothing", specHead([spec(4, 10, "prompt 5")], [...M, row("user", "prompt 5")]), M.length + 1);
check("assistant row with same text doesn't count", specHead([spec(4, 10, "reply 5")], M), M.length);
check("nextN continues the last spec", nextN([spec(7, 10, "x"), spec(8, 12, "y")], { n: 1 }), 9);
check("nextN with no specs uses the plan", nextN([], { n: 9 }), 9);
process.exit(res.every(Boolean) ? 0 : 1);
