// materializeRows(E, specs, merges): writes spec memories into the transcript rows, only when every spec verifies.
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const lift = (start, endMark) => { const i = src.indexOf(start); if (i < 0) throw new Error("missing " + start); return src.slice(i, src.indexOf(endMark, i) + endMark.length) };
const code = [lift("const NOT_A_PROMPT", "\n"), lift("const SUMMARY", "\n"), lift("const plainUser", "\n"), (src.includes("const isSummaryRow") ? lift("const isSummaryRow", "\n") : ""), lift('const Q = "', "\n"), lift("const SECTIONS =", "\n}\n"), lift("function hashRows(", "\n}\n"), lift("function materializeRows(", "\n}\n")].join("\n");
const { materializeRows, hashRows, Q } = new Function(code + "\nreturn { materializeRows, hashRows, Q }")();
const full = (t) => `**Sequence**\n- ${t}\n**Said to me**\n- x\n**What I did and why**\n- y\n**Open**\n- z\n**Corrections**\n- ${t} c.`;
const row = (role, text) => ({ role, text, toolUses: [], toolResults: [] });
// E: 3 pre rows (memory 1-ish), then turns 0..29 (user+assistant), live rows offset by OFF from E
const OFF = 90;
const E = [...Array.from({ length: OFF }, (_, i) => row(i % 2 ? "assistant" : "user", `pre ${i}`))];
for (let t = 0; t < 30; t++) { E.push(row("user", `prompt ${t}`)); E.push(row("assistant", `reply ${t}`)) }
const M = E.slice(OFF);   // what liveRows() saw when the specs were written
const spec = (n, head, cut, mem = full(`m${n}`)) => ({ n, head, cutRow: cut, rowsHash: hashRows(M.slice(head, cut)), memory: mem });
const S = [spec(4, 2, 10), spec(5, 10, 20), spec(6, 20, 40)];
const res = [];
const check = (name, cond) => { res.push(cond); console.log(cond ? "PASS" : "FAIL", name) };
let r = materializeRows(E, S, []);
check("ok: out produced", !!r.out);
check("ok: offset found = 90", r.off === OFF);
check("ok: rows before head kept byte-identical", r.out && r.out.slice(0, OFF + 2).every((m, i) => m === E[i]));
check("ok: three recall pairs in order", r.out && [0, 2, 4].every((j, k) => r.out[OFF + 2 + j].text === `${Q} (memory ${[4, 5, 6][k]})` && r.out[OFF + 3 + j].text === S[k].memory));
check("ok: tail starts at real cut row", r.out && r.out[OFF + 8] === E[OFF + 40] && r.out.length === E.length - 38 + 6);
check("ok: removed = 38", r.removed === 38);
check("skip: a changed row inside spec 5", !materializeRows(E.map((m, i) => i === OFF + 13 ? row("user", "edited") : m), S, []).out);
check("skip: incomplete memory", !materializeRows(E, [S[0], spec(5, 10, 20, "**Sequence**\n- cut off"), S[2]], []).out);
check("skip: gap between specs", !materializeRows(E, [S[0], spec(5, 12, 20), S[2]], []).out);
check("skip: merges present", !materializeRows(E, S, [{ from: 4, to: 5 }]).out);
check("skip: no tail after last spec", !materializeRows(E.slice(0, OFF + 40), S, []).out);
check("skip: tail starts at an assistant row ", !materializeRows(E, [S[0], S[1], spec(6, 20, 39)], []).out);
check("skip: no specs", !materializeRows(E, [], []).out);
check("skip: rows not present at all", !materializeRows(E.slice(OFF + 30), S, []).out);
process.exit(res.every(Boolean) ? 0 : 1);
