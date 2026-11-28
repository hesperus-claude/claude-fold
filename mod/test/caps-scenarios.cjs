// Scenario tests for capsState/renderCaps: each case is an announcement log + lines that MUST / MUST NOT render.
// Lines are matched exactly (whole line), never as substrings.
const fs = require("fs")
const src = fs.readFileSync(process.argv[2] || "hooks/register.js", "utf8")
const a = src.indexOf("const CAPS_HEADER"), b = src.indexOf("\n", src.indexOf("const shownText"))
const m = { exports: {} }; new Function("module", src.slice(a, b) + "\nmodule.exports={capsState,renderCaps}")(m)
const { capsState, renderCaps } = m.exports
const AMB = "This is ambient context — do not narrate it to the user unless they ask or it is directly relevant to their request."
const SK = "The following skills are available for use with the Skill tool:"
const MCPH = "# MCP Server Instructions\n\nThe following MCP servers have provided instructions for how to use their tools and resources:\n\n"
const cases = [
  { name: "skill delta keeps earlier skills (same header, CC sends only new ones)",
    log: [{ type: "skill_listing", text: `${SK}\n\n- alpha: one\n- ns:beta: two\n- ns:gamma: three` },
          { type: "skill_listing", text: `${SK}\n\n- delta: four` }],
    want: ["- alpha: one", "- ns:beta: two", "- ns:gamma: three", "- delta: four"] },
  { name: "changed skill replaces its own line only",
    log: [{ type: "skill_listing", text: `${SK}\n\n- alpha: one\n- beta: two` }, { type: "skill_listing", text: `${SK}\n\n- beta: two v2` }],
    want: ["- alpha: one", "- beta: two v2"], not: ["- beta: two"] },
  { name: "agent removal applies (namespaced)",
    log: [{ type: "agent_listing_delta", text: "Available agent types for the Agent tool:\n- a: x\n- plug:b: y" },
          { type: "agent_listing_delta", text: `The following agent types are no longer available:\n- plug:b\n\n${AMB}` }],
    want: ["- a: x"], not: ["- plug:b: y"] },
  { name: "agent multi-line description kept",
    log: [{ type: "agent_listing_delta", text: "Available agent types for the Agent tool:\n- a: line one\n  line two\n- b: z" }],
    want: ["- a: line one", "  line two", "- b: z"] },
  { name: "MCP server removal applies",
    log: [{ type: "mcp_instructions_delta", text: `${MCPH}## alpha\nUse alpha.\n\n## beta\nUse beta.\n\n${AMB}` },
          { type: "mcp_instructions_delta", text: `The following MCP servers have disconnected. Their instructions above no longer apply:\nalpha\n\n${AMB}` }],
    want: ["## beta", "Use beta."], not: ["## alpha", "Use alpha."] },
  { name: "MCP heading inside instructions is not a server", servers: ["alpha", "beta"],
    log: [{ type: "mcp_instructions_delta", text: `${MCPH}## alpha\nIntro.\n\n## Usage\nALWAYS pass --safe\n\n## beta\nIntro b.\n\n## Usage\nb usage\n\n${AMB}` }],
    want: ["## alpha", "ALWAYS pass --safe", "## beta", "b usage"] },
  { name: "MCP reconnect re-adds",
    log: [{ type: "mcp_instructions_delta", text: `${MCPH}## alpha\nv1\n\n${AMB}` },
          { type: "mcp_instructions_delta", text: `The following MCP servers have disconnected. Their instructions above no longer apply:\nalpha\n\n${AMB}` },
          { type: "mcp_instructions_delta", text: `${MCPH}## alpha\nv2\n\n${AMB}` }],
    want: ["## alpha", "v2"], not: ["v1"] },
]
let fail = 0
for (const c of cases) {
  const lines = new Set(renderCaps(capsState(c.log, c.servers ? new Set(c.servers.map((x) => x.replace(/[^A-Za-z0-9_-]/g, "_"))) : undefined)).split("\n"))
  const missing = (c.want ?? []).filter((l) => !lines.has(l)), extra = (c.not ?? []).filter((l) => lines.has(l))
  const ok = !missing.length && !extra.length
  if (!ok) fail++
  console.log(ok ? "PASS" : "FAIL", c.name, missing.length ? `missing ${JSON.stringify(missing)}` : "", extra.length ? `unwanted ${JSON.stringify(extra)}` : "")
}
process.exit(fail ? 1 : 0)
