# Architecture and engineering notes

## 1. Goal decomposition & execution

The retained goal planner creates prerequisite steps when story assets are absent. SmartLoop uses annotated task resources, conflicts and dependency constraints before combining ready tasks. `task/smart_loop_progress.py` groups tasks; `task/smart_loop.py` actually uses `asyncio.gather` for independent tasks. A parallel label is not a global lock: unknown resources serialize conservatively, but correctness depends on authoritative resource declarations and execution boundaries.

The showcase invokes actual GoalPlanner and SmartLoop batch methods; only synthetic domain actions are substituted. It verifies overlap by recording the number of active tasks, not by pretending simulated latency is production speed.

## 2. Harness and recovery

ChapterPipelineExecutor owns the preparation, planning, context, writing and postprocess pipeline. Checkpoints track completed stages and outputs; resume rehydrates prior results and executes remaining stages. The benchmark creates fresh executor instances, persists real checkpoint files under temporary work directories, injects RuntimeError / TimeoutError / ConnectionError at each stage, and verifies failure state, completed stage count, sequence of resumed stages and final status. It measures stages saved relative to full restart (not time or money).

## 3. Context and memory

ContextPacket represents stable and dynamic layers. The implementation removes lower-priority discardable layers, then attempts to truncate dynamic portions while preserving stable content. Cache hints are deterministic hashes of stable layers. This is a heuristic, not a strict tokenizer guarantee for all inputs (e.g. a stable prefix larger than the budget). MemoryRouter's L0–L5 budget hints and ContextScorer are retained; the sample does not perform vector retrieval. Optional ChromaDB source is not instantiated.

## 4. Policies, storage and tools

The LLM policy layer separates transient error classification, provider switching and circuit breaking from transport. The showcase triggers a threshold and reset in the real breaker class. Original SQLite/JSON reconciliation and atomic file tests run in isolated temporary workspaces.

The seven-tool MCP server is the original self-contained connector, with a public-only adapter that binds one explicit workspace and rejects external paths/symlinks and default writes. The adapter prevents home discovery, avoids global model config and logs only metadata to stderr. The original connector's direct source-level functions are only intended for tests/internal use; direct launching is disabled. This is defense-in-depth for a local trusted demonstration, not a multi-tenant sandbox or race-proof file access boundary.

## 5. Validation and provenance

`showcase.verify` runs selected original tests with temporary HOME, USERPROFILE and data path; network connects are blocked in the test-runner process. The public integration tests launch the local MCP process over stdio. Tests are unit and synthetic integration validations, not live provider, performance or production validations.

The source manifest records the original local snapshot file hashes and release dispositions. Main adaptations: shallow package imports to avoid optional dependency initialization; shared OrchestratorResult import avoids pulling the optional full runtime into GoalRunner tests; publishing hook disabled; original MCP direct launcher replaced by scoped entrypoint. New demo, report and verification code are marked as new rather than attributed to the original source.

The original architecture supported Electron/React, HTTP and CLI entrypoints; public edition intentionally omits full app entrypoints to focus on core Python behavior and avoid exposing private publishing/user data. Full optional provider/vector flows are not tested in this edition.
