// A prompt that arrives BUNDLED behind machine lines is a cut, anchored on its whole text; machine-only rows never are.
// The failure it pins: nothing folded for hours at ~700k. Channel messages and agent reports are isMeta rows, invisible
// to messages(); the operator's two terminal pings came queued behind [channel-nudge] lines in ONE row
// ("[channel-nudge] …\n[channel-nudge] …\nGood morning! Pinging to help you fold ;)"), so REPEATS (which tests the row's
// first characters) took the prompt for a nudge. The row texts are synthetic but keep that shape exactly
// (fixtures/bundled-rows-1126.json, fixtures/README.md).
//
// The api view: every one of these rows is ONE text block of its own human message — the shape the tap applies
// anchors on (bare nudges, and prompts with a nudge in them). A <task-notification> is not a human text block there
// (the engine promotes it to a system turn).
const fs = require("fs"); const path = require("path"); const src = fs.readFileSync(process.argv[2], "utf8");
const lift = (start, endMark) => { const i = src.indexOf(start); if (i < 0) throw new Error("missing " + start); return src.slice(i, src.indexOf(endMark, i) + endMark.length) };
const opt = (start, endMark) => src.includes(start) ? lift(start, endMark) : ""   // the pre-fix file has no humanPart: red by assertion, not by a crash
const code = [
  lift("const est =", "\n"), lift("const RECALL_Q", "\n"), lift("const isRecallQ", "\n"), lift("const SUMMARY", "\n"), lift("const NOT_A_PROMPT", "\n"),
  lift("const plainUser", "\n"), opt("const humanPart", "\n"), lift("const isSummaryRow", "\n"), lift("function plan(", "\n}\n"), lift("function closedAt(", "\n}\n"),
  lift("const apiBlocks", "\n"), lift("const apiHuman", "\n"), lift("const anchorIndex", "\n"), lift("function anchorSeen(", "\n}\n"),
  lift("const anchorable", "\n"), lift("function anchorFor(", "\n}\n"),
].join("\n")
const { plan, anchorFor, anchorable } = new Function(code + "\nreturn { plan, anchorFor, anchorable }")()
const ROWS = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "bundled-rows-1126.json"), "utf8")).rows
const T = Object.fromEntries(Object.entries(ROWS).map(([k, v]) => [k, v.text]))
const HUMAN = "Good morning! Pinging to help you fold ;)"
if (!T.goodMorning.endsWith("\n" + HUMAN)) throw new Error("fixture: goodMorning is not the bundled shape")

const row = (role, text, chars = 400) => ({ role, text: chars > text.length ? text.padEnd(chars, ".") : text, toolUses: [], toolResults: [] })
const raw = (text) => ({ role: "user", text, toolUses: [], toolResults: [] })   // a real row: its text exactly, unpadded
const tail = () => { const t = []; for (let k = 0; k < 12; k++) t.push(row("assistant", `tail reply ${k}`)); return t }
// the api view of M: one human message per user row, its text as one block; a notification row is a system-reminder block
const NOTIF = /^\s*<task-notification>/
const apiOf = (M, split = {}) => M.map((m, j) => m.role !== "user" ? { role: "assistant", content: [{ type: "text", text: m.text }] }
  : split[j] ? { role: "user", content: split[j].map((text) => ({ type: "text", text })) }
  : NOTIF.test(m.text) ? { role: "user", content: [{ type: "text", text: "<system-reminder>\n[SYSTEM NOTIFICATION - NOT USER INPUT]\n" + m.text.slice(0, 80) }] }
  : { role: "user", content: [{ type: "text", text: m.text }] })
const res = []; const check = (name, got, want) => { res.push(got === want); console.log(got === want ? "PASS" : "FAIL", name, "got", JSON.stringify(got)?.slice(0, 90), "want", JSON.stringify(want)?.slice(0, 90)) }

// same layout as scheduled-not-a-cut: a head prompt, 200k, the row under test (2), 200k, a real prompt (4), the tail.
// keep 1000 / ratio 1 / maxFold 150k / minFold 40k: an eligible row 2 is the cut; an ineligible one leaves row 4.
const slot = (x) => [row("user", "Anything else"), row("assistant", "r", 200_000), raw(x), row("assistant", "r", 200_000), row("user", "A real prompt"), row("assistant", "r"), ...tail()]
const cutAt = (x, mode = "api") => { const M = slot(x); return plan(M, 1000, 1, 0, mode === "api" ? anchorable(apiOf(M), M) : () => true, 150_000, 40_000).cut }

// THE REGRESSION
check("nudge lines, then the operator's 'Good morning! Pinging to help you fold' — a cut", cutAt(T.goodMorning), 2)
check("a nudge line, then 'Hmm you're still not folding' — a cut", cutAt(T.hmm), 2)
{ const M = slot(T.goodMorning); check("…anchored on the row's WHOLE text, byte for byte (what the tap matches)", anchorFor(apiOf(M), M[2].text), T.goodMorning) }
// controls that must not move
check("control: the operator's text first, a nudge after — a cut (as before)", cutAt(T.sorry), 2)
check("bare nudge (several nudge lines) — never a cut", cutAt(T.bareNudge), 4)
check("bare nudge (one line) — never a cut", cutAt(T.bareNudge2), 4)
check("bare <task-notification> on the live path (anchorable) — never a cut", cutAt(T.bareNotification), 4)
check("bare <task-notification> even without an api view — no human part, never a cut", cutAt(T.bareNotification, "none"), 4)
check("pasted [scheduled:project] slot prompt — never a cut", cutAt(T.scheduled), 4)
check("a nudge line IN FRONT of a real [scheduled:] paste — still never a cut", cutAt(T.bareNudge2 + "\n" + T.scheduled), 4)
check("a nudge line in front of a bare [scheduled:] prompt — never a cut", cutAt(T.bareNudge2 + "\n[scheduled:daily 2026-01-01] Daily session."), 4)
check("whitespace after the nudge lines is not human text — never a cut", cutAt(T.bareNudge2 + "\n\n  \n"), 4)

// the same human text behind DIFFERENT nudges: two different rows, each anchored on its whole text; neither anchor is the
// other's block, and neither is a bare nudge, so the tap's exact-block match can't land one on the other
{
  const twin = T.bareNudge2 + "\n" + HUMAN
  const M = [row("user", "Anything else"), row("assistant", "r", 200_000), raw(T.goodMorning), row("assistant", "r", 200_000), raw(twin), row("assistant", "r", 200_000), row("user", "A real prompt"), row("assistant", "r"), ...tail()]
  const api = apiOf(M)
  const a2 = anchorFor(api, M[2].text), a4 = anchorFor(api, M[4].text)
  check("same human text, different nudges: the first anchors on its own whole text", a2, T.goodMorning)
  check("…the second on ITS whole text", a4, twin)
  check("…the two anchors differ", a2 !== a4, true)
  check("…neither anchor is a block of the other's message", !apiOf(M)[4].content.some((b) => b.text === a2) && !apiOf(M)[2].content.some((b) => b.text === a4), true)
  check("…and both stay cuts: plan takes the larger clean one under the cap (row 4)", plan(M, 1000, 1, 0, anchorable(api, M), 150_000, 40_000).cut, 4)
}
// byte-identical bundles (same nudge, same human text): not unique, so neither is a cut
{
  const M = [row("user", "Anything else"), row("assistant", "r", 200_000), raw(T.goodMorning), row("assistant", "r", 200_000), raw(T.goodMorning), row("assistant", "r", 200_000), row("user", "A real prompt"), row("assistant", "r"), ...tail()]
  check("two byte-identical bundled rows: neither is a cut", plan(M, 1000, 1, 0, anchorable(apiOf(M), M), 150_000, 40_000).cut, 6)
  // each guard alone holds: plan's uniq (no api view) and the api census (anchorSeen counts the block twice)
  check("…by plan's own uniqueness test, without an api view", plan(M, 1000, 1, 0, () => true, 150_000, 40_000).cut, 6)
  check("…and by the api census: the twin block has no anchor", anchorFor(apiOf(M), M[2].text), null)
}
// the api splits a bundled row into blocks (nudge lines | the human text): the longest-block fallback would pick a bare nudge
// line (~200 chars, recurs verbatim; specHead could never find it as a row). A bundled row anchors whole or not at all.
{
  const M = slot(T.goodMorning), lines = T.goodMorning.split("\n")
  const api = apiOf(M, { 2: [lines[0] + "\n" + lines[1], HUMAN] })
  check("a bundled row the api splits into blocks has NO anchor (never a nudge-line block)", anchorFor(api, M[2].text), null)
  check("…so plan passes it over", plan(M, 1000, 1, 0, anchorable(api, M), 150_000, 40_000).cut, 4)
  // the human text FIRST, the nudge after, split by the api: the longest block is the nudge line; the fallback must
  // take the human block, never the nudge line
  const S = slot(T.sorry), at = T.sorry.lastIndexOf("\n[channel-nudge]"), mine = T.sorry.slice(0, at), nudge = T.sorry.slice(at + 1)
  if (!(nudge.length > mine.length && nudge.startsWith("[channel-nudge]"))) throw new Error("fixture: sorry split shape")
  check("text-first row split by the api (human lines | a longer nudge line): anchors on the HUMAN block, never the nudge", anchorFor(apiOf(S, { 2: [mine, nudge] }), S[2].text), mine)
  // control: an ordinary multi-block prompt still anchors on its longest unique block (unchanged)
  const P = "a plain prompt that arrives as two blocks, the first one long enough to anchor on"
  const M2 = slot(P + "\n<system-reminder>ctx</system-reminder>"), api2 = apiOf(M2, { 2: [P, "<system-reminder>ctx</system-reminder>"] })
  check("control: an ordinary multi-block prompt still anchors on its longest block", anchorFor(api2, M2[2].text), P)
}

// THE STALL'S SHAPE: a sliver prompt just past the head, then the stretch, then the bundled row, then the keep tail.
// The FIRST loop (newest prompt before keep) is where the stall lived: it must pick the bundled row, not walk back to the sliver.
{
  const M = [row("user", "Anything else"), row("assistant", "r", 2_000), row("user", "a sliver prompt"), row("assistant", "r", 500_000), raw(T.goodMorning), row("assistant", "r", 600_000), ...tail()]
  check("stall shape: sliver behind the head, bundled row before keep: the cut is the bundled row", plan(M, 100_000, 1, 0, anchorable(apiOf(M), M), 150_000, 40_000).cut, 4)
}
{
  const M = [row("user", "Anything else"), row("assistant", "r", 2_000), row("user", "a sliver prompt"), row("assistant", "r", 600_000), raw(T.goodMorning), row("assistant", "r", 4_000), ...tail()]
  check("stall shape b: the bundled row drifted INTO the keep tail: the minFold walk takes it", plan(M, 100_000, 1, 0, anchorable(apiOf(M), M), 200_000, 40_000).cut, 4)
}
// A burst of nudges the TUI wrapped as a paste. Machine-only, so never a cut.
{
  const X = JSON.parse(fs.readFileSync(__dirname + "/fixtures/pasted-nudges.json", "utf8")).text
  const M = [row("user", "Anything else"), row("assistant", "r", 200_000), raw(X), row("assistant", "r", 200_000), row("user", "A real prompt"), row("assistant", "r"), ...tail()]
  check("a pasted burst of nudges is machine-only: passed over for the real prompt", plan(M, 1000, 1, 0, anchorable(apiOf(M), M), 150_000, 40_000).cut, 4)
}
console.log(`[bundled-prompt-cut] ${res.filter(Boolean).length} passed, ${res.filter((x) => !x).length} failed`); process.exit(res.every(Boolean) ? 0 : 1)
