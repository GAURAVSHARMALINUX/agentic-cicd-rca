"""Local open-weight model: Ollama's native /api/chat, or any OpenAI-compatible /chat/completions.

Default target is Ollama on localhost (logs never leave the machine). The same client works
for vLLM or llama.cpp server through the OpenAI-compatible API. No API key is needed for Ollama.

Why the native Ollama API: the OpenAI-compatible endpoint takes no context-size option, so the
context window is whatever the Ollama server was started with (the desktop app picks a
VRAM-based default, 4096 tokens on a 12 GB GPU). The native endpoint sends ``options.num_ctx``
with every request, so the window comes from configs/settings.yaml and the run is reproducible.
"""

from __future__ import annotations

import os
import time
from typing import Any, Literal

import httpx

from rca_agent.llm.base import LLMError, LLMResponse, Message, estimate_tokens

Api = Literal["openai", "native"]


class OpenAICompatLLM:
    def __init__(self, base_url: str, model: str, api_key_env: str | None = None,
                 max_tokens: int = 1500, timeout_s: float = 180.0,
                 transport: httpx.BaseTransport | None = None,
                 api: Api = "openai", num_ctx: int | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.name = model
        self.max_tokens = max_tokens
        self.api: Api = api
        self.num_ctx = num_ctx
        key = os.environ.get(api_key_env) if api_key_env else None
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        self.http = httpx.Client(timeout=timeout_s, headers=headers, transport=transport)

    def _post(self, url: str, body: dict[str, Any]) -> dict[str, Any]:
        try:
            r = self.http.post(url, json=body)
            r.raise_for_status()
        except httpx.HTTPStatusError as exc:  # keep the server's reason (e.g. Ollama's error text)
            raise LLMError(f"local model call failed: {exc}; body: {exc.response.text[:300]}") from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"local model call failed: {exc}") from exc
        data: dict[str, Any] = r.json()
        return data

    def chat(self, system: str, messages: list[Message]) -> LLMResponse:
        msgs = [{"role": "system", "content": system}, *messages]
        t0 = time.perf_counter()
        if self.api == "native":
            root = self.base_url[:-3] if self.base_url.endswith("/v1") else self.base_url
            options: dict[str, Any] = {"temperature": 0, "num_predict": self.max_tokens}
            if self.num_ctx:
                options["num_ctx"] = self.num_ctx
            data = self._post(f"{root}/api/chat", {"model": self.name, "messages": msgs, "stream": False,
                                                   "format": "json", "options": options})
            text = (data.get("message") or {}).get("content") or ""
            in_tok, out_tok = data.get("prompt_eval_count"), data.get("eval_count")
        else:
            data = self._post(f"{self.base_url}/chat/completions", {
                "model": self.name, "messages": msgs, "max_tokens": self.max_tokens, "temperature": 0,
                "response_format": {"type": "json_object"}})
            text = data["choices"][0]["message"]["content"] or ""
            usage = data.get("usage") or {}
            in_tok, out_tok = usage.get("prompt_tokens"), usage.get("completion_tokens")
        prompt = system + "".join(m["content"] for m in messages)
        return LLMResponse(text, int(in_tok or estimate_tokens(prompt)), int(out_tok or estimate_tokens(text)),
                           time.perf_counter() - t0, self.name)
