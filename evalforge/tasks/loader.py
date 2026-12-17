"""Strict loading of synthetic benchmark tasks."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CATEGORIES = {"retrieval", "multi_step_tool_use", "code_edit_test", "structured_extraction"}


@dataclass(frozen=True)
class Task:
    id: str
    category: str
    prompt: str
    expected_outcome: dict[str, Any]
    max_steps: int
    fixture: dict[str, Any]


def parse_task(raw: Any) -> Task:
    if not isinstance(raw, dict):
        raise ValueError("task must be an object")
    required = {"id", "category", "prompt", "expected_outcome", "max_steps", "fixture"}
    if set(raw) != required:
        raise ValueError(f"expected fields {sorted(required)}")
    if not isinstance(raw["id"], str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", raw["id"]):
        raise ValueError("invalid task id")
    if not isinstance(raw["category"], str) or raw["category"] not in CATEGORIES:
        raise ValueError("unknown category")
    if not isinstance(raw["prompt"], str) or not raw["prompt"].strip():
        raise ValueError("prompt must be nonempty")
    if type(raw["max_steps"]) is not int or not 2 <= raw["max_steps"] <= 50:
        raise ValueError("max_steps must be an integer from 2 to 50")
    expected = raw["expected_outcome"]
    if not isinstance(expected, dict) or "answer" not in expected or set(expected) - {"answer", "state"}:
        raise ValueError("expected_outcome requires answer; optional state")
    if "state" in expected and not isinstance(expected["state"], dict):
        raise ValueError("expected state must be an object")
    fixture = raw["fixture"]
    if not isinstance(fixture, dict):
        raise ValueError("fixture must be an object")
    category = raw["category"]
    if category in {"retrieval", "structured_extraction"}:
        docs = fixture.get("documents")
        if not isinstance(docs, dict) or not docs or any(
            not isinstance(k, str) or not isinstance(v, str) for k, v in docs.items()
        ):
            raise ValueError("documents must map source ids to text")
    elif category == "multi_step_tool_use":
        slots = fixture.get("availability")
        if not isinstance(slots, dict) or not slots:
            raise ValueError("availability must map participants to slots")
        if any(not isinstance(v, list) or not all(isinstance(x, str) for x in v) for v in slots.values()):
            raise ValueError("availability must map participants to lists of slot strings")
    else:
        if not isinstance(fixture.get("source"), str) or not isinstance(fixture.get("tests"), list) or not fixture["tests"]:
            raise ValueError("code fixture requires source and nonempty tests")
        for case in fixture["tests"]:
            if not isinstance(case, dict) or set(case) != {"args", "expected"} or not isinstance(case["args"], list):
                raise ValueError("invalid code test case")
    return Task(**raw)


def load_tasks(path: str | Path) -> list[Task]:
    root = Path(path)
    files = sorted(root.glob("*.json")) if root.is_dir() else [root]
    if not files:
        raise ValueError(f"no task JSON files in {root}")
    tasks = []
    for file in files:
        try:
            tasks.append(parse_task(json.loads(file.read_text(encoding="utf-8"))))
        except (OSError, ValueError, TypeError) as exc:
            raise ValueError(f"{file}: {exc}") from exc
    if len(set(t.id for t in tasks)) != len(tasks):
        raise ValueError("duplicate task ids")
    return tasks
