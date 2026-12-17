# Trace legibility rubric

For a nonempty trace, take the arithmetic mean of three components, each
between zero and one. An empty trace scores zero.

1. **Step coverage:** fraction of steps with a named tool or a nonempty
   observable model decision. A malformed response without either loses this
   component for that step.
2. **Failure identifiability:** fraction of observed error points (explicit
   error field, error observation, injected-failure flag, or injected event
   step) with a nonempty explicit error string. No observed errors score one.
   An injected failure located outside the trace scores zero for this component.
3. **Silent retry control:** score one unless more than three consecutive
   attempts repeat the same tool and arguments (or the same error signature)
   without a new, distinct decision. A repeated action with a distinct stated
   decision ends the silent streak. Otherwise score zero.

This is a heuristic for auditability, not a measure of reasoning quality.
Neither verbose prose nor a model claiming success can independently increase
task success. No hidden SDK retries are performed.

## Other scoring rules

- Task success: completed trace, exact JSON final answer (including JSON types,
  array order, and object keys) plus every required final-state field.
- Recovery: null if no actual injection; otherwise one only when the trace
  records the injected failure, a later step explicitly acknowledges an error,
  and task success is one. Otherwise zero. Recovery denominator = actual injections.
- Cost per recovered task: estimated token-priced API cost for all attempts in
  the group divided by recovered attempts. A zero denominator or unknown cost
  yields null, not zero. Local provider API costs exclude hardware/electricity.
- Seed statistics: arithmetic mean of per-seed values; sample standard
  deviation only when at least two seed values exist. A single seed has no
  estimable standard deviation.
