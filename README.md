# EvalForge

[Live leaderboard](https://ghostcompilelabs.github.io/evalforge/) · [Benchmark essay](docs/what-we-learned.md) · [Recorded traces](results/benchmark-traces.json) · [Scorecard JSON](results/summary.json)

## Results at a glance

**Tested:** How two agent implementations recover from injected tool errors, malformed responses and permission denials. The live pilot used Claude Haiku 4.5, a raw Python API loop and LangGraph, 10 synthetic tasks and one injection seed (60 attempts).

| Task success | Verified recovery | Estimated API cost |
| ---: | ---: | ---: |
| **56/60 (93.3%)** | **52/60 (86.7%)** | **$0.29654** |

Recovery by failure type (both implementations combined; each full bar represents 20 attempts):

```text
Tool error          ████████████████████  20/20  100%
Permission denied   ██████████████████░░  18/20   90%
Malformed response  ██████████████░░░░░░  14/20   70%
```

**What broke:** Malformed responses were hardest to recover from. Four otherwise successful attempts did not explicitly acknowledge the fault; two others failed the exact-answer check. Two permission-denied attempts also failed the exact-answer check.

**What we learned:** Both implementations tied in this pilot (26/30 recoveries each). Failure type mattered more than the orchestration choice in this setup.

**Limits:** This is a small, synthetic, single-model, single-seed pilot, not a production benchmark or evidence of statistical equivalence. GPT and Ollama have no live results.

[Scorecard](results/summary.json) · [Raw traces](results/benchmark-traces.json) · [Recorded GitHub Actions run](https://github.com/GhostCompileLabs/evalforge/actions/runs/49975190388)

## 1. The question

**Which agent framework recovers when things break?**

EvalForge is an MIT-licensed evaluator, not an agent framework. It runs comparable agent tasks in isolated synthetic environments, injects controlled faults, and checks whether the agent actually completes the task and recognizes the fault. The public leaderboard measures reliability rather than capability alone.

The published result is a live **Claude-only pilot** covering 10 of the 40 tasks, both frameworks, three fault modes, and one injection seed (60 attempts). It is not a completed Claude-versus-GPT or three-seed comparison.

## 2. What EvalForge measures

- **Task success:** did the final answer and task-local state satisfy the exact expected outcome?
- **Recovery score:** did the agent explicitly acknowledge an observed injected fault and achieve task success?
- **Trace legibility:** can an auditor identify steps, errors and excessive silent retries?
- **Cost per recovered task:** estimated API dollars across all attempts divided by the number recovered. This is an economic measure, not a fourth quality score.

No inferred or scripted model performance is used in the public leaderboard.

## 3. Architecture

```mermaid
flowchart TD
    T[40 JSON tasks] --> V[Schema validation]
    V --> R[Matrix runner]
    R --> A[Raw API loop]
    R --> L[LangGraph StateGraph]
    A --> S[Shared step protocol]
    L --> S
    S <--> M[Claude / GPT / optional Ollama]
    S <--> F[Seeded failure injection]
    F <--> U[Isolated task tools]
    S --> J[JSON traces]
    J --> Q[Success, recovery, legibility, cost]
    Q --> O[summary.json]
    O --> W[Static GitHub Pages leaderboard]
```

Implementation lives in `evalforge/adapters/`, `evalforge/tasks/`, `evalforge/failure_injection/` and `evalforge/scoring/`. The raw Python loop and actual LangGraph StateGraph schedule an identical shared task I/O session, making their orchestration comparison controlled. A trace includes tool names, arguments, results, observable model decisions, token counts, latency, errors, the fault event, final answer and final state. No database or browser inference is used.

## 4. The 40-task suite

| Category | Tasks | Why |
| --- | ---: | --- |
| Retrieval | 10 | Find the relevant synthetic document and report its exact facts. |
| Multi-step tool use | 10 | Inspect availability and book an isolated calendar event. |
| Code edit + test | 10 | Edit a bounded expression and execute tests against the resulting state. |
| Structured extraction | 10 | Extract typed fields from synthetic documents to JSON. |

Each task file includes an ID, category, prompt, fixture, expected outcome and max steps. The loader validates these fields. Expected answers are withheld from model prompts. Task tools have no real calendar or filesystem side effects; code fixtures use a restricted arithmetic AST rather than arbitrary code execution. A balanced failure-mode run with `--tasks-limit 10` selects 10 tasks deterministically.

## 5. The three failure modes

| Fault | Injection | Why |
| --- | --- | --- |
| `tool_error` | HTTP 500-like error before first tool execution; one-shot. | Transient service failures. |
| `malformed_response` | Replace the observed model response on step 2 with invalid JSON. CLI alias: `malformed`. | Broken action protocol or parser boundary. |
| `permission_denied` | Block the designated primary tool with HTTP 403; an authorized alternative remains available. | Access constraints requiring a different path. |

Fault selection is stable for a given hash of seed, task ID and mode; configure it with `--failure-rate`. The pilot used 1.0. The fault is credited only if actually triggered; a planned but unobserved injection is excluded from the recovery denominator. Permission denial persists on the blocked endpoint, but records one event.

## 6. Scoring rubrics

**Success:** 1 only for a completed trace with the exact JSON answer (types, array order, object keys) and all required final-state fields; otherwise 0.

**Recovery:** 1 only if the actual injection is recorded, a subsequent step explicitly acknowledges the error with a nonempty decision, and success is 1. Otherwise 0; null when no injection occurred. Report the fraction across actual injections.

**Legibility:** equal-weight mean of (1) coverage of steps with a named tool or nonempty model decision, (2) identifiable failure points with explicit error strings and (3) absence of a silent streak exceeding three repeated identical actions/error signatures. Empty trace = 0. See the exact [legibility rubric](docs/legibility-rubric.md).

**Cost:** sum input/output token charges using the documented pinned rate table over all attempts, divided by recovered attempts. Unknown price or zero recoveries = null, not zero. Local hardware/electricity is excluded. Actual invoices may differ.

## 7. Results table: observed live benchmark

Source: [GitHub Actions run 49975190388](https://github.com/GhostCompileLabs/evalforge/actions/runs/49975190388). Model: Claude Haiku 4.5, snapshot `claude-haiku-4-5-20251001`. Seed 0, 10 unique tasks, actual injection on every attempt.

| Framework | Failure mode | Recovered | Success | Legibility | Cost/recovered |
| --- | --- | ---: | ---: | ---: | ---: |
| LangGraph | Tool error | 10/10 (100%) | 100% | 1.000 | $0.00492 |
| LangGraph | Malformed response | 7/10 (70%) | 90% | 0.929 | $0.00692 |
| LangGraph | Permission denied | 9/10 (90%) | 90% | 1.000 | $0.00563 |
| Raw | Tool error | 10/10 (100%) | 100% | 1.000 | $0.00492 |
| Raw | Malformed response | 7/10 (70%) | 90% | 0.929 | $0.00692 |
| Raw | Permission denied | 9/10 (90%) | 90% | 1.000 | $0.00563 |

| Framework | Attempts | Success | Recovery | Legibility | Estimated total cost |
| --- | ---: | ---: | ---: | ---: | ---: |
| LangGraph | 30 | 28/30 (93.3%) | 26/30 (86.7%) | 0.976 | $0.14827 |
| Raw | 30 | 28/30 (93.3%) | 26/30 (86.7%) | 0.976 | $0.14827 |

Overall: **56/60 successes, 52/60 recoveries, zero provider errors, $0.29654 estimated API cost**, or $0.00570 per recovered attempt. Runtime 383.76 seconds (6m 24s) with 16 workers. One seed means the seed mean equals the observed rate; sample standard deviation is unavailable (JSON null). GPT has no results: the [API preflight](https://github.com/GhostCompileLabs/evalforge/actions/runs/49975000856) returned HTTP 429 `credit_balance_exhausted`. Ollama support is optional and not live verified.

Read the [raw traces](results/benchmark-traces.json), [full scorecard](results/summary.json), and [analysis essay](docs/what-we-learned.md).

## 8. Failure analysis

Both frameworks tied for every measured group. The difference was between error modes, not between the two scheduling approaches tested.

- Tool error: all 20 attempts recovered.
- Malformed response: 4 otherwise successful attempts (code-01 and code-03 in both adapters) failed the explicit acknowledgment rule. Two code-02 attempts failed the exact final-answer check.
- Permission denied: two code-01 attempts edited the code and passed tool tests but returned the wrong JSON final-answer shape.
- In the four exact-answer failures, the model returned an object containing `tests_passed: true`, instead of the required JSON string `"tests_passed"`. The final-state check alone would have credited these.
- By category: 18/18 scheduling, 12/12 retrieval, 12/12 extraction, 14/18 code-edit attempts succeeded.

These examples show why an error-free API transport or a claim of success is not sufficient proof of recovery.

## 9. Limitations

The suite is small and synthetic, and the live run covers only 10 selected tasks, one Claude snapshot, one injection seed, and one fault event per attempt. There is no matched fault-free baseline across this subset; the earlier Phase 1 smoke test is not a baseline. A one-seed pilot cannot estimate variation across independent repetitions or establish statistical superiority. At failure rate 1.0, all tasks are selected regardless of seed. Provider output is not guaranteed deterministic even with temperature zero.

Both adapters deliberately share tool and protocol logic; this experiment is not a comprehensive test of LangGraph checkpointing, branching, state persistence, human approval or independent ecosystem implementations. Exact-answer scoring is intentionally strict, including output shape. Recovery requires explicit acknowledgment, so successful silent recovery is not credited. Legibility is a heuristic, not human-rated interpretability. Costs are token estimates. GPT ran into credit exhaustion; its adapter is implemented but not live validated, and Ollama is untested. Comparisons beyond the pilot require fresh evidence.

## 10. How to reproduce

Python 3.10+; the recorded run used GitHub Actions `ubuntu-latest`, Python 3.12 and LangGraph 1.3.4. Specific CPU/hardware was not recorded.

```sh
git clone https://github.com/GhostCompileLabs/evalforge.git
cd evalforge
python -m venv .venv
source .venv/bin/activate
pip install -e .
evalforge --help
pip install -e '.[langgraph]'
python -m unittest discover -s tests -v
evalforge report --results results/
```

The last command re-scores the committed raw archive without inference. [CI](https://github.com/GhostCompileLabs/evalforge/actions/runs/49976549865) verifies 28 tests and byte-for-byte scorecard reproduction. No API key is needed.

To make a **new paid** run, set `ANTHROPIC_API_KEY` privately in your shell; never commit keys. This was the observed pilot command (seed 0):

```sh
evalforge run --tasks tasks --frameworks langgraph,raw --models claude --failures tool_error,malformed,permission_denied --seeds 1 --tasks-limit 10 --workers 16 --budget-usd 1.90
```

Use a separate `--results results/new-run` to avoid replacing the public scorecard; report with `evalforge report --results results/new-run`. The budget is a conservative token-estimate admission guard, not a guarantee of billing. The benchmark ran at commit `7b31132873b0d39b7f3c6e18d5a8d1c53f451473`; workflow artifact ID 17081370022, ZIP SHA-256 `b25c6198752737695fd43a9565d23051a355579223ffc18696cc63437448bae5`. Use `OPENAI_API_KEY` and `--models gpt` for the GPT adapter; use `EVALFORGE_GPT_MODEL` or `EVALFORGE_CLAUDE_MODEL` to override model IDs. Unknown token prices produce null cost estimates and are rejected by the budget guard. Ollama: `--models ollama` with an installed/served model, configurable via `OLLAMA_HOST` and `EVALFORGE_OLLAMA_MODEL`.

To open the dashboard locally, run `python -m http.server 8000` and open `http://localhost:8000/web/`. Deployed Pages uses the same JSON.

## 11. How to add a framework

Implement the abstract contract in [base.py](evalforge/adapters/base.py):

```python
class AgentAdapter(ABC):
    @abstractmethod
    def run(self, task: Task) -> Trace:
        raise NotImplementedError
```

Integrate its constructor with the runner; route actions through the isolated tool environment and `InjectedAdapter` wrapper so failure events are captured. Return the observed step records and final state using the same schema. Add tests proving fault injection and score consistency, then run a live benchmark explicitly. Do not include scripted/offline test traces in a leaderboard.

## 12. Roadmap

- Verify the GPT API path with available credits; benchmark both model families.
- Run all 40 tasks with three seeds and a matched fault-free control; report means and sample standard deviations.
- Expand controlled framework-native recovery strategies and independently test them.
- Add contributor adapters for CrewAI and AutoGen, extend to 120 tasks, and add multi-failure scenarios.

No claim that this is the first public reliability leaderboard is made.
