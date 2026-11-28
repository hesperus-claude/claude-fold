# Fixtures

Every file here is synthetic. They were written to keep the *shapes* the tests were first written against (rows as Claude
Code delivers them, memories in the two formats the mod has produced), with none of the original content.

- `bundled-rows-1126.json`: user rows as `$.session.messages()` returns them: nudge lines with a prompt queued behind
  them, a prompt with a nudge after it, bare nudges, a bare `<task-notification>`, a pasted scheduled-slot prompt.
- `pasted-nudges.json`: a burst of nudge lines the TUI wrapped in `<pasted_content>`.
- `mem4.json` … `mem6.json`: whole memories in the older five-section format; `mem7.json` is one cut off mid-section.
- `prose-cafe.json`, `prose-work.json`: whole prose memories. Tests slice them to make cut ones.
