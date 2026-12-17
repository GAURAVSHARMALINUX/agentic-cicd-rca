"""Offline deterministic stand-in for an LLM.

PURPOSE: run the full pipeline (graph, tools, parsing, evaluation) with no network, no key and
no cost, e.g. on a viva laptop or in CI. It imitates the *protocol* of a ReAct model with a
small hand-written investigation policy.

WARNING: this is an expert-system heuristic, not a language model. Its accuracy says nothing
about LLMs and must NEVER be reported as an experimental result. Use provider "anthropic" or
"ollama" for real numbers.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

from rca_agent.llm.base import LLMResponse, Message, estimate_tokens
from rca_agent.models import Category

_LINE = re.compile(r"^\s*(\d+)\| (.*)$", re.MULTILINE)
_OBS = re.compile(r"^Observation from (\w+):\n(.*)$", re.DOTALL)
_PKG = [
    re.compile(r"Unable to locate package ([\w.+-]+)"),
    re.compile(r"/pool/\w+/[\w+-]+/[\w.+-]+/([\w.+-]+?)_[\w.~+:-]+\.deb"),
    re.compile(r"No matching distribution found for ([\w.+-]+)"),
    re.compile(r"Depends: ([\w.+-]+)"),
]
_TEST = [
    re.compile(r"FAILED ([\w/.-]+::[\w\[\]-]+)"),
    re.compile(r"Failed (\w+\.\w+[\w.]*)"),
    re.compile(r"--- FAIL: (\w+)"),
]


class OfflineMockLLM:
    name = "offline-mock"

    def __init__(self) -> None:
        from rca_agent.baselines.keyword import load_rules

        self.rules = load_rules()

    # ------------------------------------------------------------------ helpers
    def _scores(self, lines: list[tuple[int, str]]) -> tuple[dict[Category, float], dict[Category, list[int]]]:
        from rca_agent.baselines.keyword import score_lines

        return score_lines(self.rules, lines)

    @staticmethod
    def _log_lines(text: str) -> list[tuple[int, str]]:
        return [(int(m.group(1)), m.group(2)) for m in _LINE.finditer(text)]

    @staticmethod
    def _first(patterns: list[re.Pattern[str]], text: str) -> str | None:
        for p in patterns:
            m = p.search(text)
            if m:
                return m.group(1)
        return None

    def _respond(self, obj: dict[str, Any], system: str, messages: list[Message], t0: float) -> LLMResponse:
        text = json.dumps(obj)
        prompt = system + "".join(m["content"] for m in messages)
        return LLMResponse(text, estimate_tokens(prompt), estimate_tokens(text), time.perf_counter() - t0, self.name)

    # ------------------------------------------------------------------ entry
    def chat(self, system: str, messages: list[Message]) -> LLMResponse:
        t0 = time.perf_counter()
        log_text = messages[0]["content"]
        lines = self._log_lines(log_text)
        if "ACTION PROTOCOL" not in system:
            return self._respond(self._final_from(lines, {}), system, messages, t0)

        obs: dict[str, str] = {}
        for m in messages[1:]:
            if m["role"] == "user":
                mo = _OBS.match(m["content"])
                if mo:
                    obs[mo.group(1)] = mo.group(2)
        if any("Tool budget used up" in m["content"] for m in messages if m["role"] == "user"):
            return self._respond({"thought": "budget", "final": self._final_from(lines, obs)}, system, messages, t0)

        nxt = self._next_action(lines, log_text, obs)
        if nxt is not None:
            return self._respond(nxt, system, messages, t0)
        return self._respond({"thought": "Enough evidence collected.", "final": self._final_from(lines, obs)},
                             system, messages, t0)

    # ------------------------------------------------------------------ policy
    def _next_action(self, lines: list[tuple[int, str]], log_text: str, obs: dict[str, str]) -> dict[str, Any] | None:
        scores, hits = self._scores(lines)
        err = next((t for _, t in lines if re.search(r"(?i)error|E: |fail", t)), lines[0][1] if lines else "")
        plan: list[tuple[str, dict[str, Any], str]] = [
            ("search_knowledge_base", {"query": err[:200]}, "Look for similar past incidents first."),
        ]
        envish = scores[Category.DEPENDENCY] + scores[Category.AGENT] + scores[Category.CREDENTIALS] > 0
        if envish or re.search(r"(?i)apt|pip|npm|docker|fetch", log_text):
            pkg = self._first(_PKG, log_text) or ""
            plan.append(("check_package_mirror", {"package": pkg}, "Is the mirror/package really unavailable?"))
            plan.append(("check_agent_health", {}, "Rule out disk/DNS/proxy problems on this agent."))
        test = self._first(_TEST, log_text)
        if test:
            plan.append(("get_test_history", {"test_name": test}, "Does this test fail intermittently?"))
        if test or scores[Category.CODE] > 0:
            plan.append(("get_commit_diff", {}, "Did the commit touch the failing code?"))
        if scores[Category.CONFIG] > 0 or "$(" in log_text:
            plan.append(("read_pipeline_config", {}, "Check the pipeline YAML for the referenced input."))
        for tool, args, thought in plan:
            if tool not in obs:
                return {"thought": thought, "action": tool, "args": args}
        return None

    def _final_from(self, lines: list[tuple[int, str]], obs: dict[str, str]) -> dict[str, Any]:
        scores, hits = self._scores(lines)

        def j(name: str) -> dict[str, Any]:
            try:
                v = json.loads(obs.get(name, ""))
                return v if isinstance(v, dict) else {}
            except json.JSONDecodeError:
                return {}

        mirror, agent, tests = j("check_package_mirror"), j("check_agent_health"), j("get_test_history")
        diff = obs.get("get_commit_diff", "")
        cat: Category | None = None
        sub, why, conf = None, "", "medium"
        pkg_info: dict[str, Any] = next(iter((mirror.get("package") or {}).values()), {}) if mirror else {}

        if mirror.get("auth_status") in ("expired", "revoked", "invalid") or mirror.get("http_status") in (401, 403):
            cat, sub, why = Category.CREDENTIALS, "token_expired", f"Mirror auth status is {mirror.get('auth_status')}."
        elif agent and float(agent.get("disk_free_gb", 99)) < 1:
            cat, sub, why = Category.AGENT, "disk_full", f"Agent had {agent.get('disk_free_gb')} GB free disk."
        elif agent and agent.get("dns_ok") is False and mirror.get("reachable_from_reference_agent") is True:
            cat, sub, why = (Category.AGENT, "network_or_dns",
                             "Mirror reachable from a reference agent, but DNS failed on this agent.")
        elif mirror and mirror.get("reachable_from_reference_agent") is False:
            cat, sub, why = Category.DEPENDENCY, "mirror_unavailable", "Mirror unreachable from all agents."
        elif mirror.get("sync_in_progress") is True:
            cat, sub, why = (Category.DEPENDENCY, "index_stale_or_hash_mismatch",
                             "Mirror was mid-sync, so index and pool were inconsistent.")
        elif pkg_info.get("present") is False:
            cat, sub, why = Category.DEPENDENCY, "package_missing", "Requested package is not on the mirror snapshot."
        elif tests:
            h = next(iter(tests.values()))
            runs = [r for r in h.get("last_runs", []) if r in ("pass", "fail")]
            fail_ratio = runs.count("fail") / len(runs) if runs else 0.0
            if h.get("known_flaky") or 0.05 <= fail_ratio <= 0.6 and not h.get("touched_by_commit"):
                cat, sub, why = (Category.FLAKY, "timing_or_race",
                                 f"Test history is intermittent (fail ratio {fail_ratio:.0%}) and commit does not touch it.")
            elif diff and "no commit diff" not in diff:
                cat, sub, why = Category.CODE, "test_assertion", "Test was stable before; the commit changes the tested code."
        if cat is None:
            kb = obs.get("search_knowledge_base", "")
            m = re.search(r"category=(\w+)", kb)
            if m and m.group(1) in Category.__members__:
                scores[Category(m.group(1))] += 2  # RAG hint
            from rca_agent.baselines.keyword import pick

            cat, _ = pick(scores)
            why = "Based on error lines" + (" and a similar past incident." if m else ".")
            conf = "medium" if obs else "low"
        errish = [n for n, t in lines if re.search(r"(?i)^Err:|^\s*E: |error|fail|denied|unauthori", t)]
        ev_lines = hits.get(cat, [])[:2] or errish[:2]
        text = dict(lines)
        evidence = [{"line_start": n, "line_end": n, "role": "cause", "text": text.get(n, "")} for n in ev_lines]
        first = text.get(ev_lines[0], "") if ev_lines else ""
        from rca_agent.baselines.keyword import GENERIC_FIX

        return {"category": cat.value, "subcategory": sub, "root_cause": f"{why} First error: {first.strip()[:200]}",
                "evidence": evidence, "confidence": conf, "suggested_fix": GENERIC_FIX[cat]}
