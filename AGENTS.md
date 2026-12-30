# Story Engine public edition

- This repository is a focused core engineering showcase, not the complete desktop application.
- Run `python -m showcase.verify` and `python -m showcase --json results/showcase.json` before changing measured outcomes; regenerate the report with `python -m showcase.report`.
- Use synthetic fixtures and isolate the data and home paths. Do not introduce production prompts, credentials, private story files, publisher sessions or real user data.
- Preserve original execution semantics and distinguish mock domain actions from real core behavior. Update the source manifest when adapting retained files.
- Do not re-enable external publishing or automatic user-home discovery in the demo. MCP remains scoped and write-disabled by default.
- Do not market synthetic metrics as production SLA or wall-clock speedup. Optional provider/vector flows are reference code until separately validated.
