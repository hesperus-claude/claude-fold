// The turn-end decision and invisibleFold must plan with the same cut rules. If the turn end plans WITHOUT
// anchorable/maxFold/minFold it can see a large fold ending at an unanchorable row and take the "fold" path, while
// invisibleFold re-plans with anchorable, finds too little and skips: every turn end, fold path, skip, and the write
// path (the pre-written memory, the diagnostics) never runs.
const fs = require("fs"); const src = fs.readFileSync(process.argv[2], "utf8");
const res = []; const check = (name, ok) => { res.push(ok); console.log(ok ? "PASS" : "FAIL", name) }
const i = src.indexOf("const path = turnPath(p, c, h, matSkipped)")
const body = src.slice(src.lastIndexOf("      const p = ", i), i)
const call = body.slice(0, body.indexOf("\n"))
check("the turn-end plan passes the anchorable filter in invisible mode", /anchorable\(/.test(call))
check("the turn-end plan passes maxFold and minFold", /c\.maxFold,\s*c\.minFold\)/.test(call))
const fold = src.slice(src.indexOf("async function invisibleFold"), src.indexOf("async function invisibleFold") + 1200)
check("invisibleFold plans with anchorable, maxFold, minFold (unchanged)", /plan\(M, c\.keep, calib\.ratio, specHead\(specs, M\), anchorable\(api, M\), c\.maxFold, c\.minFold\)/.test(fold))
process.exit(res.every(Boolean) ? 0 : 1)
