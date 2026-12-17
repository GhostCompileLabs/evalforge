"""Minimal HTTP provider boundary. No SDK, no automatic retries."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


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

    def __init__(self, alias: str):
        self.alias = alias
        if alias == "claude":
            self.model_id = os.getenv("EVALFORGE_CLAUDE_MODEL", "claude-haiku-4-5-20251001")
            self.key = os.getenv("ANTHROPIC_API_KEY")
            self.key_name = "ANTHROPIC_API_KEY"
            self.url = "https://api.anthropic.com/v1/messages"
        elif alias == "gpt":
            self.model_id = os.getenv("EVALFORGE_GPT_MODEL", "gpt-4.1-mini-2025-04-14")
            self.key = os.getenv("OPENAI_API_KEY")
            self.key_name = "OPENAI_API_KEY"
            self.url = "https://api.openai.com/v1/chat/completions"
        else:
            raise ConfigurationError(f"unsupported model: {alias}")
        if not self.key:
            raise ConfigurationError(f"{self.key_name} is not set; no live call was made.")

    def _post(self, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        req = Request(self.url, json.dumps(payload).encode(), {"Content-Type": "application/json", **headers}, method="POST")
        try:
            with urlopen(req, timeout=45) as response:
                return json.load(response)
        except HTTPError as exc:
            # Never log headers, credentials, or arbitrary error response bodies.
            raise ProviderError(f"{self.alias} HTTP {exc.code}") from None
        except (URLError, TimeoutError, OSError) as exc:
            raise ProviderError(f"{self.alias} transport error ({type(exc).__name__})") from None
        except (ValueError, TypeError):
            raise ProviderError(f"{self.alias} invalid response envelope") from None

    def complete(self, system: str, messages: list[dict[str, str]]) -> ModelReply:
        try:
            if self.alias == "claude":
                body = self._post(
                    {"model": self.model_id, "max_tokens": 700, "temperature": 0,
                     "system": system, "messages": messages},
                    {"x-api-key": self.key, "anthropic-version": "2023-06-01"},
                )
                text = "".join(c["text"] for c in body["content"] if c["type"] == "text")
                usage = body["usage"]
                return ModelReply(text, usage["input_tokens"], usage["output_tokens"])
            body = self._post(
                {"model": self.model_id, "max_completion_tokens": 700, "temperature": 0,
                 "messages": [{"role": "system", "content": system}, *messages]},
                {"Authorization": f"Bearer {self.key}"},
            )
            usage = body["usage"]
            return ModelReply(body["choices"][0]["message"]["content"] or "", usage["prompt_tokens"], usage["completion_tokens"])
        except (KeyError, TypeError, IndexError):
            raise ProviderError(f"{self.alias} unsupported response envelope") from None
