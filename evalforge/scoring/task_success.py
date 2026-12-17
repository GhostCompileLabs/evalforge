"""Exact JSON result and required state checks."""
from typing import Any

from evalforge.tasks.loader import Task


def json_equal(actual: Any, expected: Any) -> bool:
    # JSON booleans must not compare equal to integers under Python semantics.
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(json_equal(actual[k], v) for k, v in expected.items())
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(json_equal(a, e) for a, e in zip(actual, expected))
    return actual == expected


def task_success(trace: dict, task: Task) -> int:
    expected = task.expected_outcome
    state = trace.get("final_state", {})
    return int(
        trace.get("status") == "completed"
        and json_equal(trace.get("final_answer"), expected["answer"])
        and isinstance(state, dict)
        and all(k in state and json_equal(state[k], v) for k, v in expected.get("state", {}).items())
    )
