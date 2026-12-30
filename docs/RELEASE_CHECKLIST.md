# Public release checklist

## Prepared and locally verified

- [x] Separate Python showcase (original snapshot unchanged).
- [x] No desktop packaging, external publishing connector/login automation, local settings, Git history, internal docs, runtime outputs or original test11 story fixture files in this candidate.
- [x] Synthetic example and isolated no-key demo.
- [x] MCP scoped public entrypoint, default write denial and path rejection tests.
- [x] Selected original and new integration tests passed locally.
- [x] Fault benchmark output recorded with model-mocking and baseline limitations.
- [x] Source manifest with original hashes and adapted-path list.
- [x] GitHub Actions workflow authored, **not yet run remotely**.

## Remaining author review and release follow-up

- [ ] Confirm the code is personally owned/authorized for public distribution (including original business logic and any third-party fragments).
- [ ] Verify intended license and copyright holder; add LICENSE and dependency notices.
- [ ] Conduct human review of all retained prompts, comments, test strings and source files for confidential content. Pattern matching alone cannot certify absence of secrets or private IP.
- [ ] Inspect the clean release tree and avoid copying original repository Git history, local configs, credentials or generated data.
- [ ] Run a fresh dependency install on your machine and confirm CI on GitHub.
- [ ] Optional: add a short screen-recorded demo using only synthetic input.
- [x] Repository name and public visibility selected by author; engineering showcase publication requested.

The candidate does not contain actual user data intentionally. Full end-to-end LLM generation, provider/vector DB compatibility, Electron packaging, live external services and internet-facing security are not verified. Do not promote the offline synthetic indicators as production quality, real-world reliability or actual time savings.
