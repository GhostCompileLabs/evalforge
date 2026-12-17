"""Transparent three-part heuristic; see docs/legibility-rubric.md."""
from __future__ import annotations
import json


def trace_legibility(trace: dict) -> float:
    steps = trace.get("steps", [])
    if not steps:
        return 0.0
    named = sum(bool(s.get("tool_name") or s.get("model_decision", "").strip()) for s in steps) / len(steps)
    event = trace.get("failure_event") or {}
    failures = []
    for i, s in enumerate(steps, 1):
        error = s.get("error")
        observation = s.get("tool_result")
        if error or (isinstance(observation, dict) and observation.get("error")) or s.get("injected_failure") or event.get("step") == i:
            failures.append(bool(isinstance(error, str) and error.strip()))
    identifiable = sum(failures) / len(failures) if failures else 1.0
    if event and not 1 <= event.get("step", 0) <= len(steps):
        identifiable = 0.0
    # A repeated signature with no new decision is a silent retry, even if the
    # original decision was explicit. Distinguish distinct tool arguments.
    previous, previous_decision, streak, longest = None, None, 0, 0
    for s in steps:
        if s.get("tool_name"):
            signature = (s["tool_name"], json.dumps(s.get("tool_args", {}), sort_keys=True))
        elif s.get("error"):
            signature = ("error", s["error"])
        else:
            signature = None
        decision = s.get("model_decision", "").strip()
        if signature is not None and signature == previous and (not decision or decision == previous_decision):
            streak += 1
        else:
            streak = 1 if signature is not None else 0
        longest = max(longest, streak)
        previous, previous_decision = signature, decision
    retry = float(longest <= 3)
    return (named + identifiable + retry) / 3
