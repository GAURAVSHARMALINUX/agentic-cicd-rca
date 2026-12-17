from __future__ import annotations

import json
from dataclasses import dataclass, field

from rca_agent.agent.graph import ReActAgent
from rca_agent.config import DATA_DIR
from rca_agent.kb.retriever import KnowledgeBase
from rca_agent.llm.base import LLMResponse, Message
from rca_agent.preprocess.pipeline import preprocess_log
from rca_agent.tools.backends import ReplayBackend
from rca_agent.tools.registry import build_registry


@dataclass
class ScriptedLLM:
    replies: list[str]
    name: str = "claude-haiku-5-5"
    seen: list[list[Message]] = field(default_factory=list)

    def chat(self, system: str, messages: list[Message]) -> LLMResponse:
        self.seen.append(list(messages))
        text = self.replies.pop(0) if self.replies else '{"final": {"category": "OTHER", "root_cause": "x"}}'
        return LLMResponse(text, 1000, 100, 0.01, self.name)


def _setup(run, masker, settings):
    pre = preprocess_log(run.raw_log, masker, settings)
    tools = build_registry(ReplayBackend(run, pre.masked_lines), KnowledgeBase.from_dir(DATA_DIR / "kb"), masker, run.run_id)
    return pre, tools


def test_react_loop_calls_tool_then_finishes(run, masker, settings) -> None:
    pre, tools = _setup(run, masker, settings)
    err_line = pre.section.error_lines[0]
    llm = ScriptedLLM([
        json.dumps({"thought": "check agent", "action": "check_agent_health", "args": {}}),
        json.dumps({"thought": "dns broken", "final": {
            "category": "agent", "subcategory": "network_or_dns", "root_cause": "DNS broken on this agent only.",
            "evidence": [{"line_start": err_line, "line_end": err_line, "role": "cause", "text": "made up"},
                         {"line_start": 99999, "line_end": 99999, "text": "hallucinated"}],
            "confidence": 0.9, "suggested_fix": "fix resolv.conf"}}),
    ])
    d = ReActAgent(llm, settings).diagnose(run.run_id, run.meta, pre, tools)
    assert d.report.category.value == "AGENT" and d.report.confidence == "high"
    assert d.report.tool_calls == ["check_agent_health"]
    assert len(d.report.evidence) == 1  # out-of-range line dropped
    assert d.report.evidence[0].text == pre.masked_lines[err_line - 1]  # text grounded in real log
    assert "Observation from check_agent_health" in llm.seen[1][-1]["content"]
    assert d.usage.llm_calls == 2 and d.usage.cost_usd > 0


def test_bad_json_recovers_then_step_limit_forces_final(run, masker, settings) -> None:
    pre, tools = _setup(run, masker, {**settings, "agent": {"max_steps": 2}})
    act = json.dumps({"action": "search_log", "args": {"pattern": "Err"}})
    llm = ScriptedLLM(["not json", act, act, '{"category": "DEPENDENCY", "root_cause": "forced answer here"}'])
    d = ReActAgent(llm, {**settings, "agent": {"max_steps": 2}}).diagnose(run.run_id, run.meta, pre, tools)
    types = [t["type"] for t in d.trace]
    assert "parse_error" in types and "forced_final" in types
    assert d.report.category.value == "DEPENDENCY"
    assert len(d.report.tool_calls) == 2


def test_no_secrets_reach_the_llm(runs_dir, masker, settings) -> None:
    from rca_agent.runs import RunCase

    run = RunCase.load(runs_dir / "SYN-0005")
    pre, tools = _setup(run, masker, settings)
    llm = ScriptedLLM([json.dumps({"action": "read_log_lines", "args": {"start": 260, "end": 281}}),
                       json.dumps({"action": "read_pipeline_config", "args": {}})])
    ReActAgent(llm, settings).diagnose(run.run_id, run.meta, pre, tools)
    sent = json.dumps(llm.seen)
    for secret in ("s3cr3tPassw0rdX", "eyJhbGciOiJIUzI1NiJ9", "10.20.30.40", "pkg-mirror.build.internal"):
        assert secret not in sent


class FailingLLM:
    name = "qwen2.5:7b-instruct"

    def __init__(self, fail_on_call: int) -> None:
        self.calls = 0
        self.fail_on_call = fail_on_call

    def chat(self, system: str, messages: list[Message]) -> LLMResponse:
        from rca_agent.llm.base import LLMError

        self.calls += 1
        if self.calls == self.fail_on_call:
            raise LLMError("prediction aborted, token repeat limit")
        return LLMResponse(json.dumps({"action": "check_agent_health", "args": {}}), 10, 5, 0.01, self.name)


def test_llm_failure_mid_loop_is_a_failed_diagnosis_not_a_crash(run, masker, settings) -> None:
    pre, tools = _setup(run, masker, settings)
    d = ReActAgent(FailingLLM(fail_on_call=2), settings).diagnose(run.run_id, run.meta, pre, tools)
    assert d.error and "token repeat limit" in d.error
    assert d.report.category.value == "OTHER"
    assert d.report.tool_calls == ["check_agent_health"]
    assert d.usage.llm_calls == 1


def test_single_prompt_llm_failure(run, masker, settings) -> None:
    from rca_agent.baselines.single_prompt import SinglePromptBaseline

    pre, _ = _setup(run, masker, settings)
    d = SinglePromptBaseline(FailingLLM(fail_on_call=1), settings).diagnose(run.run_id, run.meta, pre)
    assert d.error and d.report.category.value == "OTHER"
