"""One interface for every model: hosted (Claude), local open-weight (Ollama, or any
OpenAI-compatible server such as vLLM), and an offline deterministic mock.

The agent uses a plain-text JSON action protocol instead of provider-native tool calling, so
the *same* prompts and parser work with small local models that lack tool-calling support.
This keeps the hosted-vs-local comparison fair.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Literal, Protocol, TypedDict


class Message(TypedDict):
    role: Literal["user", "assistant"]
    content: str


@dataclass
class LLMResponse:
    text: str
    input_tokens: int
    output_tokens: int
    seconds: float
    model: str


class LLMError(RuntimeError):
    pass


class LLM(Protocol):
    name: str  # model id, used for pricing

    def chat(self, system: str, messages: list[Message]) -> LLMResponse: ...


_FENCE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


def extract_json(text: str) -> dict[str, Any]:
    """Parse the first JSON object in a model reply (tolerates code fences and prose)."""
    m = _FENCE.search(text)
    candidates = [m.group(1)] if m else []
    start = text.find("{")
    if start != -1:
        depth = 0
        in_str = False
        esc = False
        for i, ch in enumerate(text[start:], start):
            if in_str:
                esc = (ch == "\\") and not esc
                if ch == '"' and not esc:
                    in_str = False
                elif ch != "\\":
                    esc = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    candidates.append(text[start : i + 1])
                    break
    for c in candidates:
        try:
            obj = json.loads(c)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return obj
    raise LLMError(f"no JSON object in model reply: {text[:200]!r}")


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def make_llm(settings: dict[str, Any], provider: str | None = None) -> LLM:
    cfg = settings.get("llm", {})
    provider = provider or cfg.get("provider", "ollama")
    if provider == "offline-mock":
        from rca_agent.llm.mock import OfflineMockLLM

        return OfflineMockLLM()
    if provider == "anthropic":
        from rca_agent.llm.anthropic_llm import AnthropicLLM

        a = cfg.get("anthropic", {})
        return AnthropicLLM(model=a.get("model", "claude-sonnet-5-5"), effort=a.get("effort", "low"),
                            max_tokens=int(a.get("max_tokens", 4000)), api_key_env=a.get("api_key_env"))
    if provider in ("ollama", "openai-compatible"):  # "openai-compatible" kept as an alias
        from rca_agent.llm.openai_compat import OpenAICompatLLM

        o = cfg.get("ollama") or cfg.get("openai_compatible") or {}
        api = o.get("api") or ("native" if provider == "ollama" else "openai")
        if api not in ("native", "openai"):
            raise ValueError(f"llm.ollama.api must be 'native' or 'openai', got {api!r}")
        num_ctx = o.get("num_ctx")
        return OpenAICompatLLM(base_url=o.get("base_url", "http://localhost:11434/v1"),
                               model=o.get("model", "qwen2.5:14b-instruct"),
                               api_key_env=o.get("api_key_env"), max_tokens=int(o.get("max_tokens", 1500)),
                               timeout_s=float(o.get("timeout_s", 180)),
                               api="native" if api == "native" else "openai",
                               num_ctx=int(num_ctx) if num_ctx else None)
    raise ValueError(f"unknown llm provider {provider!r}")


def cost_usd(settings: dict[str, Any], model: str, input_tokens: int, output_tokens: int) -> float:
    table: dict[str, dict[str, float]] = settings.get("pricing_usd_per_mtok", {})
    price = table.get(model) or table.get("default-local") or {"input": 0.0, "output": 0.0}
    return (input_tokens * price["input"] + output_tokens * price["output"]) / 1_000_000
