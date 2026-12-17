# EvalForge

**Which agent framework recovers when things break?**

EvalForge is an open-source evaluation harness for comparing agent architectures under controlled failure. It is not an agent framework.

## Development status

Phase 1 is verified: [live Claude workflow run #2](https://github.com/GhostCompileLabs/evalforge/actions/runs/49973070702) generated three real trace files with zero provider errors in 23 seconds. Inspection found one task met its expected outcome; one model claimed a fix without editing code, and one failed extraction. This is a smoke test, not a leaderboard. Phase 2 adds LangGraph, 40 tasks and seeded faults; its live matrix is pending. Offline test traces must never be used as model measurements.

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

| Category | Tasks |
| --- | ---: |
| Retrieval | 10 |
| Multi-step scheduling | 10 |
| Code edit + test | 10 |
| Structured extraction | 10 |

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

Each step records the named tool, arguments, result, brief action summary, input/output token counts, latency, raw response, and errors. Traces record the exact configured model ID, provenance, termination status, final answer and state. A completed trace is **not** yet a scored success. No leaderboard percentages are reported until scoring is implemented.

### Adapter extension point

Implement `evalforge.adapters.base.AgentAdapter.run(task) -> Trace`. Provider calls use one shared JSON action protocol, with no hidden transport retries. The shared task tool surface provides a consistent environment for later adapter comparisons.

### Verification and next gate

The unit suite uses explicitly labeled scripted clients to validate protocol handling and trace production without incurring API charges. These are software tests, not model performance data. Phase 1 live verification is complete. Phase 2 uses identical structured JSON action schemas in both APIs; a raw Python loop and LangGraph StateGraph independently schedule the same task I/O. The fault injector selects tasks using SHA-256 of seed, task ID and mode. Permission denial blocks the designated primary endpoint for the task while a separate authorized alternative remains available. Malformed response replaces step-two output; tool error returns HTTP 500 before first tool execution. No provider retry is hidden.

Run the matrix using:

```sh
pip install -e '.[langgraph]'
evalforge run --tasks tasks --frameworks langgraph,raw --models claude,gpt --failures tool_error,malformed,permission_denied --seeds 1 --tasks-limit 10 --workers 16
```

Limited failure runs use a deterministic category-balanced subset. Seeds control fault selection, not model randomness. The GPT-4.1 mini snapshot is deprecated with announced shutdown January 14, 2027; override the model ID for future runs and record that change.

Phase 2 offline CI: [18 tests passed](https://github.com/GhostCompileLabs/evalforge/actions/runs/49974102174), including real LangGraph 1.3.4. A separate **Paid API preflight** workflow validates Claude and GPT before the full matrix. The preflight and matrix have conservative estimated API admission caps of $0.10 and $1.90 respectively; provider invoices remain authoritative. The default automated checks make no paid API calls.

## Live pilot results (Phase 3)

The approved Claude-only [matrix run](https://github.com/GhostCompileLabs/evalforge/actions/runs/49975190388)
completed 60 attempts in 383.76 seconds, with zero provider errors and 60 actual
injections. The exact model snapshot was `claude-haiku-4-5-20251001`. Both
frameworks scored 28/30 strict task successes and 26/30 acknowledged recoveries.
The total token-priced estimate was $0.29654; GPT was not included because its
preflight returned `credit_balance_exhausted`. This is a one-seed, ten-task
pilot, not the full 40-task, three-seed comparison.

The observed traces are preserved in [results/benchmark-traces.json](results/benchmark-traces.json)
and the deterministic aggregation in [results/summary.json](results/summary.json).
Reproduce the report without inference or paid API calls:

```sh
evalforge report --results results/
```
