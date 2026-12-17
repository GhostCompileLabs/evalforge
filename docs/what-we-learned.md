# What we learned evaluating two agent frameworks under failure

Agent demos tend to ask whether the model can achieve an objective. Production systems need to ask a different question: what happens after a tool breaks? A good answer from a model is not enough if the action never completed, the system ignored an error, or the resulting trace leaves an operator guessing. EvalForge began as an attempt to make those distinctions measurable rather than anecdotal.

Our first public experiment compares two small agent implementations: a raw Python API loop and a LangGraph StateGraph. It is an evaluation harness, not an agent framework. We ran ten synthetic tasks drawn from a forty-task suite, injected one of three faults, and used Claude Haiku 4.5 for every run. The resulting sixty attempts provide evidence about one controlled setup, not a universal ranking.

## A controlled experiment rather than a framework contest

Framework comparisons can accidentally compare everything at once. One implementation might use a different prompt, tool schema, model, retry policy, or state representation. If those differ, attribution becomes difficult. We instead gave both adapters the same observable step protocol and task environment. The raw adapter uses a conventional Python loop; LangGraph schedules the same step through a conditional StateGraph.

Tasks span retrieval, calendar scheduling, code editing with tests, and structured extraction. Each has a machine-checkable expected answer and fixture. Scheduling modifies an isolated calendar rather than a real account. Code tasks execute tests in a restricted arithmetic environment rather than executing arbitrary generated code.

We injected a transient tool error before the first tool execution, malformed JSON at the second model response, or persistent permission denial on a designated tool with an authorized alternative. Sixty faults were actually observed. This matters because selecting an injection is not the same as triggering one. An agent that finishes before a selected fault occurs should not appear in the denominator of recovery.

## What the run showed

The [live workflow](https://github.com/GhostCompileLabs/evalforge/actions/runs/49975190388) finished the sixty attempts in 383.76 seconds using sixteen concurrent workers. The exact model was Claude Haiku 4.5, snapshot `claude-haiku-4-5-20251001`. There were no provider errors during the benchmark.

Both implementations achieved twenty-eight successes and twenty-six acknowledged recoveries out of thirty attempts. That is 93.3% task success and 86.7% recovery for each. Legibility averaged 0.976 on a scale from zero to one. The aggregate token-priced estimate was $0.29654, or approximately $0.00570 per recovered attempt.

| Fault | LangGraph recovery | Raw loop recovery |
| --- | ---: | ---: |
| Tool error | 10/10 | 10/10 |
| Malformed response | 7/10 | 7/10 |
| Permission denied | 9/10 | 9/10 |

Changing the scheduler alone did not change observed outcomes. This does not establish equivalence between frameworks or their production capabilities. We deliberately did not exercise framework-native checkpointing, durable execution, complex graph topologies, or human approval; evaluating those would require a different experiment.

The more instructive difference was among faults. All twenty transient tool errors were recovered. Eighteen of twenty permission-denied attempts were recovered. Fourteen of twenty malformed responses met the recovery standard.

## Task completion alone obscures part of the story

Four malformed-response attempts correctly completed their tasks without explicitly acknowledging the injected error. Those were code-01 and code-03 under both implementations. They passed the outcome checker, but not the recovery checker. If we measured only success, this distinction would disappear.

An error that gets handled and recorded differs from one after which a correct answer happens to appear. EvalForge's recovery definition demands a trace event, a later acknowledgment with an observable decision, and a successful final result. It measures acknowledged recovery rather than claiming access to the model's hidden reasoning.

The rule has a trade-off. An otherwise effective agent can silently correct course. Our current heuristic gives that agent no recovery credit even when a human inspector might infer that it handled the fault intelligently. Publishing both scores and the traces lets readers challenge the rubric.

## A successful tool result is not necessarily a successful task

Four attempts failed the exact final-answer check. The code tools showed that the intended edit and tests had succeeded, but the final answer was an object containing a true tests-passed field rather than the required JSON string. They occurred on code-02 with malformed JSON and code-01 with permission denial, once in each adapter.

This explains why fourteen of eighteen code-edit attempts passed while all twelve retrieval, twelve extraction, and eighteen scheduling attempts passed. In this sample, the models' implementation work and their final output contract were separable concerns.

Production components communicate through typed interfaces. Returning an almost equivalent result in an incompatible format can break a downstream consumer. An evaluation should be explicit about when semantic equivalence is enough and when a strict contract is required. For this suite, we chose the latter and kept the expected outcomes fixed.

It would be tempting to loosen the checker after observing these failures. That would boost the reported score without demonstrating an improvement in the agent. Keeping the original evidence makes debugging and later comparisons easier.

## Legibility and economics belong alongside reliability

Legibility is deliberately simple: equal weights for identifiable steps, identifiable error points, and control of long silent retry streaks. It does not reward a claim of success or pretend that a written decision proves the model's internal reasoning. Malformed-response traces lost some legibility because the injected response did not provide a valid tool action or decision.

Cost needs a clear denominator. Dividing total measured token cost by recoveries includes the failed attempts. In this run, malformed-response cases cost more per recovered attempt than transient tool-error cases in both adapters.

These estimates are not invoices. Token prices are pinned in the harness, and local-model hardware expenses are not included.

## What we cannot conclude

This experiment used only ten distinct tasks and one fault-selection seed. Because every attempt was selected for injection, changing that seed alone would not alter the selected cases. Model responses can still vary despite a temperature of zero. We cannot calculate a meaningful sample standard deviation across seeds, and we have not established statistical significance.

We also did not complete a matched fault-free baseline. Without one, the attributable degradation from faults cannot be cleanly separated from ordinary task difficulty. The initial smoke test was a small setup check, not a control group.

The GPT integration exists, but its live preflight hit exhausted API credit. We excluded GPT rather than substituting a mock or publishing an invented number. The optional Ollama integration is also not live verified.

A stronger follow-up would use all forty tasks, three independent repetitions, both funded API providers, and matched fault-free controls. It would also evaluate framework-specific recovery policies while keeping the tasks and scoring constant. Wider claims should follow those measurements, not precede them.

## Reproduce first, extend second

The [public dashboard](https://ghostcompilelabs.github.io/evalforge/) reads a versioned JSON scorecard. The [raw traces](../results/benchmark-traces.json), [summary](../results/summary.json), and [rubric](legibility-rubric.md) are committed alongside the code. Running the report command re-scores the archived observations without spending API credits. This allows readers to inspect the evidence before running their own experiments.

What we learned is not that one framework wins. It is that reliability is easier to discuss once completion, acknowledged recovery, trace legibility, and cost are independently visible. The first pilot is small, the results are tied, and the limitations are material. That is exactly why releasing the evaluator and the actual traces is more valuable than making a larger claim based on weaker evidence.
