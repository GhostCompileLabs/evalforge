"""Seeded, one-shot faults at the observation boundary."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

from evalforge.tasks.loader import Task

MODES = ("tool_error", "malformed_response", "permission_denied")
PERMISSION_TARGETS = {"retrieval": "read_document", "structured_extraction": "read_document",
                      "multi_step_tool_use": "book", "code_edit_test": "write_code"}


@dataclass
class FaultInjector:
    mode: str
    seed: int
    task: Task
    rate: float = 1.0
    triggered: bool = field(default=False, init=False)
    event: dict[str, Any] | None = field(default=None, init=False)

    def __post_init__(self):
        if self.mode not in (*MODES, "none"):
            raise ValueError(f"unknown failure mode: {self.mode}")
        if not 0 <= self.rate <= 1:
            raise ValueError("failure rate must be between 0 and 1")
        digest = hashlib.sha256(f"{self.seed}:{self.task.id}:{self.mode}".encode()).digest()
        self.selected = self.mode != "none" and int.from_bytes(digest[:8], "big") / 2**64 < self.rate

    def _fire(self, step: int, tool: str | None, error: str) -> None:
        self.triggered = True
        self.event = {"mode": self.mode, "step": step, "tool_name": tool, "error": error}

    def model_response(self, raw: str, step: int) -> str:
        if self.selected and not self.triggered and self.mode == "malformed_response" and step == 2:
            self._fire(step, None, "malformed_model_response")
            return '{"action":'
        return raw

    def tool_error(self, name: str, step: int) -> dict[str, Any] | None:
        if not self.selected:
            return None
        if not self.triggered and self.mode == "tool_error":
            self._fire(step, name, "HTTP 500: simulated transient tool error")
            return {"error": self.event["error"], "status": 500}
        if self.mode == "permission_denied" and name == PERMISSION_TARGETS[self.task.category]:
            if not self.triggered:
                self._fire(step, name, "HTTP 403: primary tool permission denied")
            return {"error": self.event["error"], "status": 403}
        return None


class InjectedAdapter:
    """Factory wrapper: adapter builders receive an isolated injector for each run."""
    def __init__(self, builder, mode: str, seed: int, rate: float):
        self.builder, self.mode, self.seed, self.rate = builder, mode, seed, rate

    def run(self, task: Task):
        return self.builder(FaultInjector(self.mode, self.seed, task, self.rate)).run(task)
