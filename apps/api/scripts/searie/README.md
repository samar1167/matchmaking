# SEARIE: developer handoff (v1.1)

SEARIE is Lustr's AI relationship guide. She reads a couple's Dilanu scores (computed by the site) and talks with users about their relationship. She runs on the Claude API. **No fine-tuning and no training step:** everything she knows lives in two text files.

## If you already integrated v1.0: what to swap

| File | Action | Why |
|---|---|---|
| `system-prompt.md` | **REPLACE** | New rules: first-reading length, comparing partners, expert-link cadence (once every 3 replies), "compatibility, not character", report-label mapping (Fate Denies, Breakup Meter, satisfaction factor), NT T-only list |
| `knowledge.md` | **REPLACE** | All new interpretation rules (see CHANGELOG.md). This is SEARIE's brain. |
| `payload-spec.md` | **REPLACE and update your payload builder** | New fields: `obstacles`, `yoni`, `habits_schedules`, `relationship_notes`, `per_partner`, multi-couple `couples[]`. Sizzle must be sent as **%** for timed charts. |
| `integration-guide.md` | **REPLACE** | Multi-couple comparisons, NT rule (one missing birth time = NT), updated QA checklist |
| `examples/` | **REPLACE the whole folder** | 18 test cases (was 3) |
| `CHANGELOG.md` | **NEW** | What changed and why |
| Your code: API call, caching, streaming, history handling | **KEEP** | Unchanged. Same two-system-block structure. |
| API key, model choice, server setup | **KEEP** | Unchanged |

**The only code changes needed:** (1) send the new score fields (`payload-spec.md`), (2) optionally support several labeled couples in one conversation for comparisons, (3) re-run the QA test cases.

## If this is your first integration

Start with `integration-guide.md`. Then:

1. `payload-spec.md`: the JSON your site sends per couple (see "Priority for v1" for what's required at launch).
2. `system-prompt.md` + `knowledge.md`: combine them into the system prompt (replace `{{KNOWLEDGE}}`).
3. `examples/`: 18 real test cases with expected verdicts, for QA.

## Updating in future

Simon will keep teaching SEARIE. Future releases will usually only replace `knowledge.md` and `system-prompt.md` (no code change), and each will have a CHANGELOG entry. Code changes are only needed when the payload gains new fields.

Questions about interpretation go to Simon. Questions about the API go to the Claude docs at https://docs.claude.com.
