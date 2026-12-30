# Story Engine — Core Engineering Showcase

[中文](README.md) · [Architecture](docs/ARCHITECTURE.md) · [Measured results](results/showcase.json) · [Offline report](results/demo.html)

A long-horizon multi-agent runtime and context-management showcase. Long-form narrative is the workload used to exercise state, resource conflicts, factual consistency and recovery.

This release candidate preserves the original project's Python core implementation, while providing a small offline demonstration adapter and explicit test boundaries. It is not a replacement engine or a claim of production benchmarking.

## Quick start

Python 3.12 was verified locally. No API key is required. Installing the pinned dependency may require a network connection.

```bash
python -m pip install -r requirements.txt
python -m showcase --json results/showcase.json
python -m showcase.verify --json results/tests.json
python -m showcase.report
```

Open `results/demo.html` locally. The report is generated from actual JSON outputs.

| Feature | Reproducible result |
|---|---|
| Goal planning | Five prerequisite/generation steps on an empty synthetic work |
| Resource-aware execution | Two independent actions overlap; conflicting / unknown actions are split |
| Context control | Heuristic token estimate goes from 193 to 33 under a 40-token example budget |
| Checkpoint recovery | 15/15 injected failures recover; 30 of 75 repeated stage executions avoided |
| MCP | Seven real stdio tools; out-of-scope paths and default writes rejected |
| Selected tests | 234 passing: 193 core, 37 MCP, 4 public integration |

The recovery benchmark mocks domain stage outputs but exercises the genuine executor and file checkpoint I/O. No actual provider requests, model-quality claims, wall-clock speedup claims, or production SLA claims are made. Token estimates are internal heuristics.

## Source map

- Runtime and planning: `python_langgraph/agent_os/`, `python_langgraph/task/`.
- Context and memory: `python_langgraph/context_os/`, `python_langgraph/memory/`.
- Harness: `python_langgraph/chapter_pipeline/executor.py`.
- Transport policies: `python_langgraph/llm/`.
- MCP: `connector/bin/server.py` and the scoped launcher `showcase/mcp.py`.
- Synthetic benchmarks: `showcase/`; provenance: `docs/source-manifest.json`.

Launch one local MCP workspace with `python -m showcase.mcp --workspace examples/beacon`. It does not discover personal files or read global model settings. Write access requires explicit opt-in; this is not an OS sandbox.

Desktop and external publisher integration, historical data and private configuration are omitted. Full provider/Chroma workflows remain reference source and are not supported by the offline dependency set. This is a public engineering showcase; final licensing and copyright details remain pending the original author's review; see [release checklist](docs/RELEASE_CHECKLIST.md).
