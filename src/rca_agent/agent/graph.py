"""LangGraph ReAct agent (Yao et al., ICLR 2023): reason -> act -> observe loop.

Graph:
    START -> reason --(action)--> act -> reason ...
                    --(final)---> END
                    --(bad JSON / step limit)--> force_final -> END
"""

from __future__ import annotations

import json
import time
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from rca_agent.agent.budget import fit_to_budget
from rca_agent.agent.prompts import agent_system, user_prompt
from rca_agent.llm.base import LLM, LLMError, Message, cost_usd, extract_json
from rca_agent.models import Category, Diagnosis, RCAReport, Usage, failed_diagnosis
from rca_agent.postprocess import finalize_report
from rca_agent.preprocess.pipeline import PreprocessedLog
from rca_agent.tools.registry import ToolRegistry


class AgentState(TypedDict, total=False):
    messages: list[Message]
    tool_calls: int
    parse_errors: int
    pending: dict[str, Any] | None
    final: dict[str, Any] | None
    trace: list[dict[str, Any]]
    error: str | None


class ReActAgent:
    method = "agent"

    def __init__(self, llm: LLM, settings: dict[str, Any]) -> None:
        self.llm = llm
        self.settings = settings
        agent_cfg = settings.get("agent", {})
        self.max_steps = int(agent_cfg.get("max_steps", 8))
        budget = agent_cfg.get("context_budget_tokens")
        self.budget_tokens: int | None = int(budget) if budget else None
        self.chars_per_token = float(agent_cfg.get("chars_per_token", 2.5))

    def _build(self, tools: ToolRegistry, usage: Usage, system: str) -> Any:
        def call_llm(messages: list[Message]) -> str:
            r = self.llm.chat(system, messages)
            usage.add(r.input_tokens, r.output_tokens, r.seconds)
            usage.cost_usd += cost_usd(self.settings, r.model, r.input_tokens, r.output_tokens)
            return r.text

        def fit(msgs: list[Message], trace: list[dict[str, Any]]) -> list[Message]:
            """Keep the prompt under the context budget; log every shortening in the trace."""
            if self.budget_tokens is None:
                return msgs
            res = fit_to_budget(system, msgs, self.budget_tokens, self.chars_per_token)
            if res.shortened or res.cut or res.tokens_after > self.budget_tokens:
                trace.append({"type": "context_shortened", "observations_shortened": res.shortened,
                              "latest_observation_cut": res.cut, "est_tokens_before": res.tokens_before,
                              "est_tokens_after": res.tokens_after, "budget_tokens": self.budget_tokens,
                              "still_over_budget": res.tokens_after > self.budget_tokens})
            return res.messages

        def reason(state: AgentState) -> AgentState:
            trace = list(state.get("trace", []))
            msgs = fit(list(state["messages"]), trace)
            try:
                text = call_llm(msgs)
            except LLMError as exc:
                trace.append({"type": "llm_error", "error": str(exc)})
                return {"error": str(exc), "pending": None, "trace": trace}
            msgs.append({"role": "assistant", "content": text})
            try:
                obj = extract_json(text)
            except LLMError as exc:
                msgs.append({"role": "user", "content": f"Your reply was not valid JSON ({exc}). Reply with ONE JSON object."})
                trace.append({"type": "parse_error", "text": text[:300]})
                return {"messages": msgs, "parse_errors": state.get("parse_errors", 0) + 1, "pending": None, "trace": trace}
            if isinstance(obj.get("final"), dict):
                trace.append({"type": "final", "thought": obj.get("thought", "")})
                return {"messages": msgs, "final": obj["final"], "pending": None, "trace": trace}
            if isinstance(obj.get("action"), str):
                return {"messages": msgs, "pending": obj, "trace": trace}
            msgs.append({"role": "user", "content": "Reply must contain either \"action\" or \"final\"."})
            return {"messages": msgs, "parse_errors": state.get("parse_errors", 0) + 1, "pending": None, "trace": trace}

        def act(state: AgentState) -> AgentState:
            p = state["pending"] or {}
            name, args = str(p.get("action")), p.get("args") or {}
            t0 = time.perf_counter()
            obs = tools.call(name, args if isinstance(args, dict) else {})
            trace = list(state.get("trace", []))
            trace.append({"type": "tool", "thought": p.get("thought", ""), "tool": name, "args": args,
                          "observation": obs[:800], "seconds": round(time.perf_counter() - t0, 4)})
            msgs = list(state["messages"])
            msgs.append({"role": "user", "content": f"Observation from {name}:\n{obs}"})
            return {"messages": msgs, "tool_calls": state.get("tool_calls", 0) + 1, "pending": None, "trace": trace}

        def force_final(state: AgentState) -> AgentState:
            trace = list(state.get("trace", []))
            msgs = list(state["messages"])
            msgs.append({"role": "user", "content": "Tool budget used up. Reply now with the final JSON object."})
            msgs = fit(msgs, trace)
            try:
                text = call_llm(msgs)
                obj = extract_json(text)
                final = obj.get("final") if isinstance(obj.get("final"), dict) else obj
                trace.append({"type": "forced_final"})
            except LLMError as exc:
                final = None
                trace.append({"type": "forced_final_failed", "error": str(exc)})
            return {"messages": msgs, "final": final, "trace": trace}

        def after_reason(state: AgentState) -> str:
            if state.get("final") is not None or state.get("error"):
                return "end"
            if state.get("parse_errors", 0) >= 2 or state.get("tool_calls", 0) >= self.max_steps:
                return "force_final"
            return "act" if state.get("pending") else "reason"

        def after_act(state: AgentState) -> str:
            return "force_final" if state.get("tool_calls", 0) >= self.max_steps else "reason"

        g: StateGraph[AgentState] = StateGraph(AgentState)
        g.add_node("reason", reason)
        g.add_node("act", act)
        g.add_node("force_final", force_final)
        g.add_edge(START, "reason")
        g.add_conditional_edges("reason", after_reason, {"end": END, "act": "act", "reason": "reason",
                                                         "force_final": "force_final"})
        g.add_conditional_edges("act", after_act, {"reason": "reason", "force_final": "force_final"})
        g.add_edge("force_final", END)
        return g.compile()

    def diagnose(self, run_id: str, run_meta: dict[str, Any], pre: PreprocessedLog, tools: ToolRegistry) -> Diagnosis:
        t0 = time.perf_counter()
        usage = Usage()
        system = agent_system(tools.describe(), self.max_steps)
        graph = self._build(tools, usage, system)
        state: AgentState = {"messages": [{"role": "user", "content": user_prompt(run_meta, pre.summary())}],
                             "tool_calls": 0, "parse_errors": 0, "pending": None, "final": None, "trace": [],
                             "error": None}
        out: AgentState = graph.invoke(state, config={"recursion_limit": 4 * self.max_steps + 10})
        final = out.get("final")
        calls = [str(t["tool"]) for t in out.get("trace", []) if t.get("type") == "tool"]
        if out.get("error"):
            usage.wall_seconds = time.perf_counter() - t0
            d = failed_diagnosis(run_id, self.method, f"LLM call failed: {out['error']}", usage, out.get("trace", []))
            d.report.tool_calls = calls
            return d
        if final is None:
            report = RCAReport(run_id=run_id, method=self.method, category=Category.OTHER,
                               root_cause="Agent did not produce a valid final answer.", confidence="low",
                               tool_calls=calls)
        else:
            report = finalize_report(final, run_id, self.method, pre, tool_calls=calls)
        usage.wall_seconds = time.perf_counter() - t0
        return Diagnosis(report=report, usage=usage, trace=out.get("trace", []))


def trace_to_text(trace: list[dict[str, Any]]) -> str:
    return "\n".join(json.dumps(t, default=str) for t in trace)
