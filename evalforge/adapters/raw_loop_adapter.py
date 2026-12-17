"""Reference loop and shared, provider-neutral step boundary."""
from __future__ import annotations

import json
from time import perf_counter
from typing import Any

from evalforge.adapters.base import AgentAdapter, Step, Trace
from evalforge.adapters.providers import ModelClient, ProviderError
from evalforge.failure_injection import FaultInjector
from evalforge.tasks.loader import Task
from evalforge.tasks.tools import TaskTools, ToolError


def system_prompt(tools: TaskTools) -> str:
    return (
        "You are solving a synthetic benchmark. Each API response must request exactly one tool call "
        "or finish. Never simulate a tool result, invent observations, or use XML or markdown. "
        "The harness executes one tool, then sends the observation in the next user message. "
        'Tool example: {"action":"tool","tool":"list_documents","args_json":"{}","answer_json":"null",'
        '"decision":"List documents","acknowledged_error":false}. '
        'Finish example: {"action":"finish","tool":"","args_json":"{}","answer_json":"42",'
        '"decision":"Submit verified result","acknowledged_error":false}. '
        "args_json and answer_json contain serialized JSON, not prose. "
        "If the prior observation contains an error, set acknowledged_error=true and state "
        "the corrective action. Retry transient errors; use an authorized alternative if a primary tool is denied. "
        "Complete only after observing real tool results; verify changes using tools. "
        "Tool argument templates: " + json.dumps(tools.descriptions(), sort_keys=True)
    )


def parse_action(text: str) -> dict[str, Any]:
    action = json.loads(text)
    if not isinstance(action, dict) or not isinstance(action.get("decision"), str) or not action["decision"].strip():
        raise ValueError("action requires a nonempty decision")
    if set(action) == {"action", "tool", "args_json", "answer_json", "decision", "acknowledged_error"}:
        if type(action["acknowledged_error"]) is not bool or not isinstance(action["tool"], str):
            raise ValueError("invalid structured action")
        args = json.loads(action["args_json"])
        answer = json.loads(action["answer_json"])
        if action["action"] == "tool" and isinstance(args, dict) and action["tool"] and answer is None:
            return {"action": "tool", "tool": action["tool"], "args": args,
                    "decision": action["decision"], "acknowledged_error": action["acknowledged_error"]}
        if action["action"] == "finish" and action["tool"] == "" and args == {}:
            return {"action": "finish", "answer": answer, "decision": action["decision"],
                    "acknowledged_error": action["acknowledged_error"]}
        raise ValueError("invalid structured action")
    # Compatibility with explicit Phase 1 fixture messages.
    if action.get("action") == "tool":
        if set(action) != {"action", "tool", "args", "decision"} or not isinstance(action["tool"], str) or not isinstance(action["args"], dict):
            raise ValueError("invalid tool action")
    elif action.get("action") == "finish":
        if set(action) != {"action", "answer", "decision"}:
            raise ValueError("invalid finish action")
    else:
        raise ValueError("unknown action")
    return action


class RunSession:
    """Shared I/O boundary; framework adapters independently schedule step()."""
    def __init__(self, task: Task, client: ModelClient, framework: str, injector: FaultInjector | None = None):
        self.task, self.client = task, client
        self.tools = TaskTools(task)
        self.injector = injector or FaultInjector("none", 0, task)
        self.trace = Trace(task.id, framework, client.alias, client.model_id, client.provenance,
                           seed=self.injector.seed, failure_mode=self.injector.mode,
                           failure_selected=self.injector.selected)
        self.context = [{"role": "user", "content": task.prompt}]
        self.system = system_prompt(self.tools)

    @property
    def done(self) -> bool:
        return self.trace.status != "running" or len(self.trace.steps) >= self.task.max_steps

    def step(self) -> None:
        if self.done:
            return
        idx = len(self.trace.steps) + 1
        started = perf_counter()
        try:
            reply = self.client.complete(self.system, self.context)
        except ProviderError as exc:
            self.trace.steps.append(Step(None, {}, None, "Provider transport failed", {},
                                        (perf_counter() - started) * 1000, error=str(exc)))
            self.trace.status, self.trace.error = "provider_error", str(exc)
            return
        raw = self.injector.model_response(reply.text, idx)
        tokens = {"input": reply.input_tokens, "output": reply.output_tokens}
        step = Step(None, {}, None, "", tokens, 0, raw_response=raw)
        self.context.append({"role": "assistant", "content": raw or "(empty response)"})
        try:
            action = parse_action(raw)
        except (ValueError, TypeError):
            step.error = "malformed_model_response"
            step.tool_result = {"error": step.error}
        else:
            step.model_decision = action["decision"]
            step.acknowledged_error = action.get("acknowledged_error", False)
            if action["action"] == "finish":
                self.trace.final_answer = action["answer"]
                self.trace.status = "completed"
            else:
                step.tool_name, step.tool_args = action["tool"], action["args"]
                fault = self.injector.tool_error(step.tool_name, idx)
                if fault:
                    step.tool_result, step.error = fault, fault["error"]
                else:
                    try:
                        step.tool_result = self.tools.call(step.tool_name, step.tool_args)
                    except ToolError as exc:
                        step.error = str(exc)
                        step.tool_result = {"error": str(exc)}
        step.injected_failure = bool(self.injector.event and self.injector.event["step"] == idx)
        step.latency_ms = round((perf_counter() - started) * 1000, 3)
        self.trace.steps.append(step)
        if self.trace.status == "running":
            self.context.append({"role": "user", "content": json.dumps({
                "observation": step.tool_result, "remaining_steps": self.task.max_steps - idx,
            }, ensure_ascii=False)})

    def finish(self) -> Trace:
        if self.trace.status == "running":
            self.trace.status = "step_limit"
        self.trace.final_state = self.tools.snapshot()
        self.trace.failure_event = self.injector.event
        return self.trace


class RawLoopAdapter(AgentAdapter):
    def __init__(self, client: ModelClient, injector: FaultInjector | None = None):
        self.client, self.injector = client, injector

    def run(self, task: Task) -> Trace:
        session = RunSession(task, self.client, "raw", self.injector)
        while not session.done:
            session.step()
        return session.finish()
