"""Public adapter contract. Contributors implement run(task) -> Trace."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import Any

from evalforge.tasks.loader import Task


@dataclass
class Step:
    tool_name: str | None
    tool_args: dict[str, Any]
    tool_result: Any
    model_decision: str
    tokens: dict[str, int]
    latency_ms: float
    raw_response: str | None = None
    error: str | None = None
    injected_failure: bool = False
    acknowledged_error: bool = False


@dataclass
class Trace:
    task_id: str
    framework: str
    model: str
    model_id: str
    provenance: str
    steps: list[Step] = field(default_factory=list)
    status: str = "running"
    final_answer: Any = None
    final_state: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    seed: int = 0
    failure_mode: str = "none"
    failure_selected: bool = False
    failure_event: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class AgentAdapter(ABC):
    @abstractmethod
    def run(self, task: Task) -> Trace:
        """Run the agent on an isolated task and return observed steps."""
        raise NotImplementedError
