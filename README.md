# EvalForge

**Which agent framework recovers when things break?**

EvalForge is an open-source evaluation harness for comparing agent architectures under controlled failure. It is not an agent framework.

## Phase 1: harness

This initial release contains the raw API adapter, a validated ten-task synthetic suite, isolated tools, an installable CLI, and JSON traces. LangGraph, controlled failure injection, scoring, the public leaderboard, and the findings essay are planned for later phases. There are **no live benchmark results yet**; offline test traces must never be used as model measurements.

### Installation

Requires Python 3.10+. Clone this repository, then:

```sh
python -m venv .venv
source .venv/bin/activate
pip install -e .
evalforge --help
python -m unittest discover -s tests -v
```

### Run the Phase 1 acceptance test

Set `ANTHROPIC_API_KEY` in your shell (never commit secrets). Model IDs may be overridden via `EVALFORGE_CLAUDE_MODEL` and `EVALFORGE_GPT_MODEL`. Defaults are pinned to `claude-haiku-4-5-20251001` and `gpt-4.1-mini-2025-04-14`. Calls use real API credits. The CLI does not silently substitute a mock model.

```sh
evalforge run --tasks tasks/ --frameworks raw --models claude --tasks-limit 3
```

This attempts the first three alphabetically ordered tasks and writes one JSON trace per attempt under `results/traces/<run-id>/`. A missing key fails before running; a provider error is retained as an error trace and exits nonzero. Set `OPENAI_API_KEY` to run with GPT using `--models gpt`.

Alternatively, add the corresponding API key to GitHub repository Actions secrets, then manually run the **Phase 1 harness** workflow with **live_claude** selected. Download the resulting traces from the workflow artifacts.

### Task suite

| Category | Phase 1 tasks |
| --- | ---: |
| Retrieval | 3 |
| Multi-step scheduling | 3 |
| Code edit + test | 2 |
| Structured extraction | 2 |

Each task includes an isolated fixture in addition to its machine-checkable expected result. Expected answers are withheld from model prompts. Tools use only synthetic data; scheduling has no real calendar side effects. Code fixtures are restricted arithmetic functions interpreted from a bounded AST, not arbitrary code execution. The code tasks exercise genuine edits and executable test cases within that restricted language.

### Architecture

```mermaid
flowchart LR
  T[JSON tasks] --> V[Schema validator]
  V --> R[Raw API adapter]
  R <--> M[Claude or GPT API]
  R <--> L[Task-local tools]
  R --> J[JSON traces]
```

Each step records the named tool, arguments, result, brief action summary, input/output token counts, latency, raw response, and errors. Traces record the exact configured model ID, provenance, termination status, final answer and state. A completed trace is **not** yet a scored success. No benchmark percentages are reported in Phase 1.

### Adapter extension point

Implement `evalforge.adapters.base.AgentAdapter.run(task) -> Trace`. Provider calls use one shared JSON action protocol, with no hidden transport retries. The shared task tool surface provides a consistent environment for later adapter comparisons.

### Verification and next gate

The unit suite uses explicitly labeled scripted clients to validate protocol handling and trace production without incurring API charges. These are software tests, not model performance data. Phase 1 is live-verified only after observing three real Claude traces. Phase 2 will add LangGraph and seed-controlled fault injection, followed by the remaining 30 tasks.
