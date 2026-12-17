from __future__ import annotations

import json

import httpx
import pytest

from rca_agent.llm.base import LLMError, cost_usd, extract_json
from rca_agent.llm.openai_compat import OpenAICompatLLM


def test_extract_json_variants() -> None:
    assert extract_json('{"a": 1}') == {"a": 1}
    assert extract_json('Sure!\n```json\n{"a": {"b": "}"}}\n```') == {"a": {"b": "}"}}
    assert extract_json('thinking... {"action": "x", "args": {}} done') == {"action": "x", "args": {}}
    with pytest.raises(LLMError):
        extract_json("no json here")


def test_cost(settings) -> None:
    assert cost_usd(settings, "claude-opus-5-5", 1_000_000, 0) == pytest.approx(4.0)
    assert cost_usd(settings, "some-local-model", 10_000, 10_000) == 0.0


def test_openai_compatible_client_with_fake_server() -> None:
    seen: dict = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.update(json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"final": {"category": "AGENT"}}'}}],
                                         "usage": {"prompt_tokens": 11, "completion_tokens": 7}})

    llm = OpenAICompatLLM("http://localhost:11434/v1", "tiny", transport=httpx.MockTransport(handler))
    r = llm.chat("sys", [{"role": "user", "content": "hi"}])
    assert seen["messages"][0] == {"role": "system", "content": "sys"}
    assert (r.input_tokens, r.output_tokens, r.model) == (11, 7, "tiny")
    assert extract_json(r.text)["final"]["category"] == "AGENT"


def test_openai_compatible_error_is_llmerror() -> None:
    llm = OpenAICompatLLM("http://x/v1", "m", transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    with pytest.raises(LLMError):
        llm.chat("s", [{"role": "user", "content": "u"}])


def test_make_llm_ollama_default_and_alias() -> None:
    from rca_agent.llm.base import make_llm

    new = make_llm({"llm": {"provider": "ollama", "ollama": {"model": "m-new"}}})
    old = make_llm({"llm": {"openai_compatible": {"model": "m-old"}}}, provider="openai-compatible")
    default = make_llm({"llm": {}})
    assert isinstance(new, OpenAICompatLLM) and new.name == "m-new"
    assert isinstance(old, OpenAICompatLLM) and old.name == "m-old"
    assert isinstance(default, OpenAICompatLLM) and default.name == "qwen2.5:14b-instruct"


def test_anthropic_request_shape_without_network() -> None:
    anthropic = pytest.importorskip("anthropic")
    httpx2 = pytest.importorskip("httpx2")
    from rca_agent.llm.anthropic_llm import AnthropicLLM

    seen: dict = {}

    def handler(req):  # type: ignore[no-untyped-def]
        seen["body"] = json.loads(req.content)
        seen["beta"] = req.headers.get("anthropic-beta")
        return httpx2.Response(200, json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": [{"type": "text", "text": '{"final": {"category": "CODE"}}'}],
            "stop_reason": "end_turn", "stop_sequence": None, "usage": {"input_tokens": 12, "output_tokens": 3}})

    client = anthropic.Anthropic(api_key="test-not-real", http_client=httpx2.Client(transport=httpx2.MockTransport(handler)))
    llm = AnthropicLLM("claude-opus-5-5", effort="low", max_tokens=100, client=client)
    r = llm.chat("sys", [{"role": "user", "content": "hi"}])
    assert seen["body"]["output_config"] == {"effort": "low"} and seen["body"]["system"] == "sys"
    assert "temperature" not in seen["body"] and seen["beta"] == "server-side-fallback-2026-07-01"
    assert (r.input_tokens, r.output_tokens) == (12, 3)
