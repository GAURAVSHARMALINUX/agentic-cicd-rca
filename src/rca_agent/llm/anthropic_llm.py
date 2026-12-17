"""Hosted model: Claude via the official Anthropic Python SDK.

Credentials: the environment variable named by `api_key_env` (default ANTHROPIC_API_KEY), or the
SDK's own defaults when it is not set. Nothing is sent unless the
provider is explicitly set to "anthropic". All inputs are already masked by the caller.
"""

from __future__ import annotations

import os
import time
from typing import Any

from rca_agent.llm.base import LLMError, LLMResponse, Message


class AnthropicLLM:
    def __init__(self, model: str = "claude-sonnet-5-5", effort: str = "low", max_tokens: int = 4000,
                 client: Any | None = None, api_key_env: str | None = "ANTHROPIC_API_KEY") -> None:
        try:
            import anthropic
        except ImportError as exc:  # pragma: no cover
            raise LLMError("pip install -e '.[hosted]' to use the anthropic provider") from exc
        self._anthropic = anthropic
        if client is None:
            key = os.environ.get(api_key_env) if api_key_env else None
            client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
        self.client = client
        self.name = model
        self.effort = effort
        self.max_tokens = max_tokens

    def chat(self, system: str, messages: list[Message]) -> LLMResponse:
        msgs: list[Any] = [{"role": m["role"], "content": m["content"]} for m in messages]
        output_config: Any = {"effort": self.effort}
        t0 = time.perf_counter()
        try:
            resp = self.client.beta.messages.create(
                model=self.name,
                max_tokens=self.max_tokens,
                system=system,
                messages=msgs,
                output_config=output_config,
                # Server-side fallback on a policy decline (log text can trip safety classifiers).
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except self._anthropic.RateLimitError as exc:
            raise LLMError(f"rate limited after retries: {exc}") from exc
        except self._anthropic.APIStatusError as exc:
            raise LLMError(f"API error {exc.status_code}: {exc.message}") from exc
        except self._anthropic.APIConnectionError as exc:
            raise LLMError(f"network error: {exc}") from exc
        if resp.stop_reason == "refusal":
            raise LLMError("model declined the request (stop_reason=refusal)")
        from anthropic.types.beta import BetaTextBlock

        text = "".join(b.text for b in resp.content if isinstance(b, BetaTextBlock))
        return LLMResponse(text, resp.usage.input_tokens, resp.usage.output_tokens,
                           time.perf_counter() - t0, str(resp.model))
