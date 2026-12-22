from __future__ import annotations

import json
from dataclasses import dataclass, field

import httpx

from rca_agent.agent.budget import CUT_MARK, SHORT_MARK, estimate_prompt_tokens, fit_to_budget
from rca_agent.agent.graph import ReActAgent
from rca_agent.config import DATA_DIR
from rca_agent.kb.retriever import KnowledgeBase
from rca_agent.llm.base import LLMResponse, Message, make_llm
from rca_agent.llm.openai_compat import OpenAICompatLLM
from rca_agent.preprocess.pipeline import preprocess_log
from rca_agent.tools.backends import ReplayBackend
from rca_agent.tools.registry import build_registry


@dataclass
class ScriptedLLM:
    replies: list[str]
    name: str = "local-test"
    seen: list[list[Message]] = field(default_factory=list)

    def chat(self, system: str, messages: list[Message]) -> LLMResponse:
        self.seen.append(list(messages))
        text = self.replies.pop(0) if self.replies else '{"final": {"category": "OTHER", "root_cause": "x"}}'
        return LLMResponse(text, 1000, 100, 0.01, self.name)


def _obs(tool: str, n_lines: int) -> Message:
    body = "\n".join(f"line {i} " + "x" * 60 for i in range(n_lines))
    return {"role": "user", "content": f"Observation from {tool}:\n{body}"}


def _conversation(n_obs: int, n_lines: int) -> list[Message]:
    msgs: list[Message] = [{"role": "user", "content": "TASK: diagnose run R-1\n" + "e" * 2000}]
    for k in range(n_obs):
        msgs.append({"role": "assistant", "content": json.dumps({"action": f"tool{k}", "args": {}})})
        msgs.append(_obs(f"tool{k}", n_lines))
    return msgs


def test_under_budget_is_unchanged() -> None:
    msgs = _conversation(2, 5)
    res = fit_to_budget("sys", msgs, budget_tokens=100_000)
    assert res.messages == msgs and res.shortened == 0 and not res.cut


def test_old_observations_shortened_first_task_and_latest_kept() -> None:
    system = "s" * 3000
    msgs = _conversation(6, 40)  # ~6 x 2.7k chars of observations
    budget = 4000
    assert estimate_prompt_tokens(system, msgs, 3.0) > budget
    res = fit_to_budget(system, msgs, budget_tokens=budget, chars_per_token=3.0)
    assert res.tokens_after <= budget < res.tokens_before
    assert res.messages[0] == msgs[0]  # task input never touched
    assert res.messages[-1] == msgs[-1] and res.messages[-3] == msgs[-3]  # two latest observations kept
    assert res.shortened >= 1 and not res.cut
    first_obs = res.messages[2]["content"]
    assert first_obs == f"Observation from tool0: {SHORT_MARK} 40 lines]"
    assert [m["role"] for m in res.messages] == [m["role"] for m in msgs]  # same turn structure


def test_latest_observation_cut_when_shortening_is_not_enough() -> None:
    system = "s" * 3000
    msgs = _conversation(2, 400)  # latest observation alone is far over budget
    res = fit_to_budget(system, msgs, budget_tokens=3000, chars_per_token=3.0)
    assert res.tokens_after <= 3000 and res.cut
    last = res.messages[-1]["content"]
    assert last.startswith("Observation from tool1:\nline 0 ") and CUT_MARK in last


def test_agent_logs_shortening_in_trace_and_sends_short_prompt(run, masker, settings) -> None:
    pre = preprocess_log(run.raw_log, masker, settings)
    tools = build_registry(ReplayBackend(run, pre.masked_lines), KnowledgeBase.from_dir(DATA_DIR / "kb"),
                           masker, run.run_id)
    step = json.dumps({"thought": "look", "action": "read_log_lines", "args": {"start": 1, "end": 200}})
    llm = ScriptedLLM([step, step, step, step])
    tight = {**settings, "agent": {**settings["agent"], "max_steps": 4, "context_budget_tokens": 5000}}
    d = ReActAgent(llm, tight).diagnose(run.run_id, run.meta, pre, tools)
    events = [t for t in d.trace if t["type"] == "context_shortened"]
    assert events and all(e["est_tokens_after"] <= 5000 or e["still_over_budget"] for e in events)
    assert any(not e["still_over_budget"] for e in events)
    assert any(SHORT_MARK in m["content"] or CUT_MARK in m["content"] for m in llm.seen[-1])
    assert llm.seen[-1][0]["content"].startswith(llm.seen[0][0]["content"][:200])  # task kept


def test_ollama_native_api_sends_num_ctx() -> None:
    seen: dict = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        seen.update(json.loads(req.content))
        return httpx.Response(200, json={"message": {"role": "assistant", "content": '{"final": {}}'},
                                         "prompt_eval_count": 21, "eval_count": 5})

    llm = OpenAICompatLLM("http://localhost:11434/v1", "m", api="native", num_ctx=8192, max_tokens=99,
                          transport=httpx.MockTransport(handler))
    r = llm.chat("sys", [{"role": "user", "content": "hi"}])
    assert seen["url"] == "http://localhost:11434/api/chat"
    assert seen["options"] == {"temperature": 0, "num_predict": 99, "num_ctx": 8192}
    assert seen["format"] == "json" and seen["stream"] is False
    assert (r.input_tokens, r.output_tokens) == (21, 5)


def test_make_llm_ollama_uses_native_api_from_settings(settings) -> None:
    llm = make_llm(settings, provider="ollama")
    assert isinstance(llm, OpenAICompatLLM) and llm.api == "native" and llm.num_ctx == 8192
    alias = make_llm({"llm": {"openai_compatible": {"model": "m"}}}, provider="openai-compatible")
    assert isinstance(alias, OpenAICompatLLM) and alias.api == "openai"
