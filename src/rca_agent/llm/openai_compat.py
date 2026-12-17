"""Local open-weight model behind an OpenAI-compatible /chat/completions endpoint.

Default target is Ollama on localhost (logs never leave the machine). The same client works
for vLLM or llama.cpp server. No API key is needed for Ollama.
"""

from __future__ import annotations

import os
import time
from typing import Any

import httpx

from rca_agent.llm.base import LLMError, LLMResponse, Message, estimate_tokens


class OpenAICompatLLM:
    def __init__(self, base_url: str, model: str, api_key_env: str | None = None,
                 max_tokens: int = 1500, timeout_s: float = 180.0,
                 transport: httpx.BaseTransport | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.name = model
        self.max_tokens = max_tokens
        key = os.environ.get(api_key_env) if api_key_env else None
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        self.http = httpx.Client(timeout=timeout_s, headers=headers, transport=transport)

    def chat(self, system: str, messages: list[Message]) -> LLMResponse:
        body: dict[str, Any] = {
            "model": self.name,
            "messages": [{"role": "system", "content": system}, *messages],
            "max_tokens": self.max_tokens,
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        t0 = time.perf_counter()
        try:
            r = self.http.post(f"{self.base_url}/chat/completions", json=body)
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise LLMError(f"local model call failed: {exc}") from exc
        data = r.json()
        text = data["choices"][0]["message"]["content"] or ""
        usage = data.get("usage") or {}
        prompt = system + "".join(m["content"] for m in messages)
        return LLMResponse(text, int(usage.get("prompt_tokens") or estimate_tokens(prompt)),
                           int(usage.get("completion_tokens") or estimate_tokens(text)),
                           time.perf_counter() - t0, self.name)
