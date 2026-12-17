"""HTTP clients with one structured-action schema and visible transport errors."""
from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from evalforge.adapters.budget import BudgetGuard, BudgetExhausted

ACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["tool", "finish"]},
        "tool": {"type": "string"},
        "args_json": {"type": "string"},
        "answer_json": {"type": "string"},
        "decision": {"type": "string"},
        "acknowledged_error": {"type": "boolean"},
    },
    "required": ["action", "tool", "args_json", "answer_json", "decision", "acknowledged_error"],
    "additionalProperties": False,
}


class ConfigurationError(ValueError):
    pass


class ProviderError(RuntimeError):
    pass


@dataclass(frozen=True)
class ModelReply:
    text: str
    input_tokens: int
    output_tokens: int


class ModelClient(Protocol):
    alias: str
    model_id: str
    provenance: str

    def complete(self, system: str, messages: list[dict[str, str]]) -> ModelReply: ...


class HTTPModelClient:
    provenance = "live_api"
    budget: BudgetGuard | None = None

    def __init__(self, alias: str):
        self.alias = alias
        if alias == "claude":
            self.model_id = os.getenv("EVALFORGE_CLAUDE_MODEL", "claude-haiku-4-5-20251001")
            self.key = os.getenv("ANTHROPIC_API_KEY")
            self.key_name = "ANTHROPIC_API_KEY"
            self.url = "https://api.anthropic.com/v1/messages"
            rpm = float(os.getenv("EVALFORGE_CLAUDE_RPM", "45"))
        elif alias == "gpt":
            self.model_id = os.getenv("EVALFORGE_GPT_MODEL", "gpt-4.1-mini-2025-04-14")
            self.key = os.getenv("OPENAI_API_KEY")
            self.key_name = "OPENAI_API_KEY"
            self.url = "https://api.openai.com/v1/chat/completions"
            rpm = float(os.getenv("EVALFORGE_GPT_RPM", "120"))
        elif alias == "ollama":
            self.model_id = os.getenv("EVALFORGE_OLLAMA_MODEL", "llama3.2")
            self.key, self.key_name = "local", ""
            self.url = os.getenv("OLLAMA_HOST", "http://localhost:11434").rstrip("/") + "/api/chat"
            rpm = 120
            try:
                with urlopen(self.url.rsplit("/", 1)[0] + "/tags", timeout=3) as resp:
                    models = json.load(resp).get("models", [])
                if not any(x.get("name") in {self.model_id, self.model_id + ":latest"} for x in models):
                    raise ConfigurationError("Ollama model unavailable; install it with ollama pull")
            except (OSError, ValueError):
                raise ConfigurationError("Ollama unavailable or requested model not installed; skipped") from None
            self.provenance = "local_model"
        else:
            raise ConfigurationError(f"unsupported model: {alias}")
        if not self.key:
            raise ConfigurationError(f"{self.key_name} is not set; no live call was made.")
        if rpm <= 0:
            raise ConfigurationError("RPM limits must be positive")
        self._interval = 60 / rpm
        self._lock = threading.Lock()
        self._next = 0.0

    def _post(self, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        # Shared per-model pace. There are no implicit retries.
        with self._lock:
            start = max(time.monotonic(), self._next)
            self._next = start + self._interval
        time.sleep(max(0, start - time.monotonic()))
        encoded = json.dumps(payload).encode()
        reservation = None
        if self.budget and self.alias != "ollama":
            try:
                reservation = self.budget.reserve(self.model_id, len(encoded), 450)
            except BudgetExhausted as exc:
                raise ProviderError(str(exc)) from None
        req = Request(self.url, encoded, {"Content-Type": "application/json", **headers}, method="POST")
        body = None
        try:
            with urlopen(req, timeout=45) as response:
                body = json.load(response)
                return body
        except HTTPError as exc:
            # Preserve only known non-sensitive provider classifications, not arbitrary bodies.
            known = {"insufficient_quota", "credit_balance_exhausted", "rate_limit_exceeded",
                     "organization_usage_limit_exceeded", "organization_spend_limit_exceeded",
                     "project_spend_limit_exceeded", "api_key_spend_limit_exceeded",
                     "billing_hard_limit_reached", "invalid_api_key", "model_not_found",
                     "rate_limit_error", "authentication_error", "invalid_request_error"}
            classification = None
            try:
                error = json.loads(exc.read(8192)).get("error", {})
                for field in ("code", "type"):
                    if isinstance(error, dict) and error.get(field) in known:
                        classification = error[field]
                        break
            except (OSError, ValueError, TypeError, AttributeError):
                pass
            suffix = f" ({classification})" if classification else ""
            raise ProviderError(f"{self.alias} HTTP {exc.code}{suffix}") from None
        except (URLError, TimeoutError, OSError) as exc:
            raise ProviderError(f"{self.alias} transport error ({type(exc).__name__})") from None
        except (ValueError, TypeError):
            raise ProviderError(f"{self.alias} invalid response envelope") from None
        finally:
            if reservation:
                usage = body.get("usage", {}) if isinstance(body, dict) else {}
                inp = usage.get("input_tokens", usage.get("prompt_tokens"))
                out = usage.get("output_tokens", usage.get("completion_tokens"))
                self.budget.settle(reservation, inp, out)

    def complete(self, system: str, messages: list[dict[str, str]]) -> ModelReply:
        try:
            if self.alias == "claude":
                body = self._post(
                    {"model": self.model_id, "max_tokens": 450, "temperature": 0,
                     "system": system, "messages": messages,
                     "output_config": {"format": {"type": "json_schema", "schema": ACTION_SCHEMA}}},
                    {"x-api-key": self.key, "anthropic-version": "2023-06-01"},
                )
                text = "".join(c["text"] for c in body["content"] if c["type"] == "text")
                usage = body["usage"]
                return ModelReply(text, usage["input_tokens"], usage["output_tokens"])
            if self.alias == "ollama":
                body = self._post({"model": self.model_id, "stream": False, "format": ACTION_SCHEMA,
                    "options": {"temperature": 0, "num_predict": 450},
                    "messages": [{"role": "system", "content": system}, *messages]}, {})
                return ModelReply(body["message"]["content"], body.get("prompt_eval_count", 0), body.get("eval_count", 0))
            body = self._post(
                {"model": self.model_id, "max_completion_tokens": 450, "temperature": 0,
                 "messages": [{"role": "system", "content": system}, *messages],
                 "response_format": {"type": "json_schema", "json_schema": {"name": "evalforge_action", "strict": True, "schema": ACTION_SCHEMA}}},
                {"Authorization": f"Bearer {self.key}"},
            )
            usage = body["usage"]
            return ModelReply(body["choices"][0]["message"]["content"] or "", usage["prompt_tokens"], usage["completion_tokens"])
        except (KeyError, TypeError, IndexError):
            raise ProviderError(f"{self.alias} unsupported response envelope") from None
