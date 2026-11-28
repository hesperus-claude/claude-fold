// turn-last.json: the invisible turn end's decision, every turn. A session can fold fine while writer-last.json says
// "not yet": the fold path forks its memory inside invisibleFold and never touches the writer's file, so the one trace
// a reader has says "the writer never runs". turnPath() is the
// pure chooser; the handler must record it before dispatching, and a busy fold flag must leave a trace too.
const fs = require("fs"); const src = fs.readFileSync(process.argv[2], "utf8");
const res = []; const check = (name, got, want) => { const ok = got === want; res.push(ok); console.log(ok ? "PASS" : "FAIL", name, ok ? "" : `(got ${JSON.stringify(got)}, want ${JSON.stringify(want)})`) };
const i = src.indexOf("function turnPath("); const j = i < 0 ? -1 : src.indexOf("\n}\n", i);
check("turnPath exists", i >= 0, true);
if (i >= 0) {
  const { turnPath } = new Function(src.slice(i, j + 3) + "\nreturn { turnPath }")();
  const c = { minFold: 40_000, materializeAt: 0.6 };
  check("stretch past minFold -> fold (not the writer)", turnPath({ foldReal: 145_700 }, c, null, false), "fold");
  check("under minFold -> write", turnPath({ foldReal: 30_000 }, c, null, false), "write");
  check("exactly minFold -> fold", turnPath({ foldReal: 40_000 }, c, null, false), "fold");
  check("raw past materializeAt*window -> materialize", turnPath({ foldReal: 145_700 }, c, { window: 1e6, raw: 700_000 }, false), "materialize");
  check("materialize backed off -> fold goes on", turnPath({ foldReal: 145_700 }, c, { window: 1e6, raw: 700_000 }, true), "fold");
  check("raw under materializeAt -> fold", turnPath({ foldReal: 145_700 }, c, { window: 1e6, raw: 100_000 }, false), "fold");
  check("no window known -> never materialize", turnPath({ foldReal: 10 }, c, { window: 0, raw: 9e9 }, false), "write");
}
// the handler: records the decision BEFORE any of the three dispatches
const h0 = src.indexOf('on("turn.complete"'), h1 = src.indexOf("\n  })\n", h0); const handler = src.slice(h0, h1);
const rec = handler.indexOf("await turnLast($, { path"), fold = handler.indexOf("invisibleFold($, \"size\""), wr = handler.indexOf("write($, c, M)"), mat = handler.indexOf("materialize($, h)");
check("turn-last recorded in the handler", rec >= 0, true);
check("recorded before the fold dispatch", rec >= 0 && fold > rec, true);
check("recorded before the writer dispatch", rec >= 0 && wr > rec, true);
check("recorded before the materialize dispatch", rec >= 0 && mat > rec, true);
check("turnLast writes turn-last.json", /turn-last\.json/.test(src.slice(src.indexOf("async function turnLast"), src.indexOf("async function turnLast") + 300)), true);
// a stuck/busy fold flag used to return silently from invisibleFold
const f0 = src.indexOf("async function invisibleFold("), fbody = src.slice(f0, f0 + 400);
check("invisibleFold on a busy flag leaves a trace", /if \(folding\) \{[^\n]*turnLast\(/.test(fbody), true);
console.log(res.every(Boolean) ? "\nturn-last: all pass" : "\nturn-last: FAILURES");
process.exit(res.every(Boolean) ? 0 : 1);
