"""Read-only tools exposed to the agent.

Safety properties enforced here (not left to the prompt):
  * every tool is read-only: there is no tool that writes, re-runs or changes anything;
  * every tool output goes through the Masker before it can reach an LLM;
  * every output is truncated to ``tool_output_max_chars``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from rca_agent.kb.retriever import KnowledgeBase
from rca_agent.preprocess.masking import Masker
from rca_agent.tools.backends import ToolBackend

ToolFn = Callable[..., str]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    params: dict[str, str]  # name -> short type/description
    fn: ToolFn
    read_only: bool = True


class ToolRegistry:
    def __init__(self, masker: Masker, max_chars: int = 3000) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self.masker = masker
        self.max_chars = max_chars

    def register(self, spec: ToolSpec) -> None:
        if not spec.read_only:
            raise ValueError(f"tool {spec.name!r} is not read-only; refusing to register it")
        self._tools[spec.name] = spec

    @property
    def names(self) -> list[str]:
        return list(self._tools)

    def describe(self) -> str:
        lines = []
        for t in self._tools.values():
            args = ", ".join(f"{k}: {v}" for k, v in t.params.items()) or "no arguments"
            lines.append(f"- {t.name}({args}): {t.description}")
        return "\n".join(lines)

    def call(self, name: str, args: dict[str, Any] | None = None) -> str:
        spec = self._tools.get(name)
        if spec is None:
            return f"ERROR: unknown tool {name!r}. Available: {', '.join(self.names)}"
        try:
            kwargs = {k: v for k, v in (args or {}).items() if k in spec.params}
            out = spec.fn(**kwargs)
        except Exception as exc:  # tool errors are observations, not crashes
            out = f"ERROR: {type(exc).__name__}: {exc}"
        out = self.masker.mask(out)
        if len(out) > self.max_chars:
            out = out[: self.max_chars] + f"\n...[truncated {len(out) - self.max_chars} chars]"
        return out


def _dump(obj: Any) -> str:
    return json.dumps(obj, indent=1, sort_keys=True, default=str)


def build_registry(
    backend: ToolBackend,
    kb: KnowledgeBase,
    masker: Masker,
    run_id: str,
    max_chars: int = 3000,
    kb_top_k: int = 3,
) -> ToolRegistry:
    reg = ToolRegistry(masker, max_chars)

    def search_log(pattern: str, max_hits: int = 20) -> str:
        if len(pattern) > 200:
            return "ERROR: pattern too long"
        rx = re.compile(pattern, re.IGNORECASE)
        hits = [f"{i:>5}| {t}" for i, t in enumerate(backend.log_lines(), 1) if rx.search(t)]
        head = f"{len(hits)} matching lines"
        return head + ("\n" + "\n".join(hits[: int(max_hits)]) if hits else "")

    def read_log_lines(start: int, end: int) -> str:
        lines = backend.log_lines()
        s, e = max(1, int(start)), min(len(lines), int(end))
        if e - s > 80:
            e = s + 80
        return "\n".join(f"{i:>5}| {lines[i - 1]}" for i in range(s, e + 1)) or "no lines in range"

    def read_pipeline_config() -> str:
        return backend.pipeline_yaml() or "no pipeline definition recorded for this run"

    def get_commit_diff() -> str:
        return backend.commit_diff() or "no commit diff recorded for this run"

    def check_package_mirror(package: str = "") -> str:
        state = backend.mirror_state()
        if state is None:
            return "no mirror observation recorded for this run"
        out = {k: v for k, v in state.items() if k != "packages"}
        pkgs = state.get("packages", {})
        if package:
            out["package"] = {package: pkgs.get(package, {"present": "unknown (not recorded)"})}
        return _dump(out)

    def check_agent_health() -> str:
        state = backend.agent_health()
        return _dump(state) if state is not None else "no agent health observation recorded for this run"

    def get_test_history(test_name: str) -> str:
        hist = backend.test_history() or {}
        if test_name in hist:
            return _dump({test_name: hist[test_name]})
        matches = {k: v for k, v in hist.items() if test_name.lower() in k.lower()}
        return _dump(matches) if matches else f"no history recorded for test {test_name!r}"

    def search_knowledge_base(query: str) -> str:
        res = kb.search(query, top_k=kb_top_k, exclude_run=run_id)
        if not res:
            return "no matching incidents or runbooks"
        return "\n\n".join(
            f"[{d.doc_id}] ({d.kind}, category={d.category}, score={s:.2f}) {d.title}\n{d.body[:700]}" for d, s in res
        )

    reg.register(ToolSpec("search_log", "Regex search over the masked job log; returns matching lines with numbers.",
                          {"pattern": "str (regex)", "max_hits": "int, default 20"}, search_log))
    reg.register(ToolSpec("read_log_lines", "Read a range of masked log lines (max 80).",
                          {"start": "int", "end": "int"}, read_log_lines))
    reg.register(ToolSpec("read_pipeline_config", "Read the pipeline YAML at the failing commit.", {}, read_pipeline_config))
    reg.register(ToolSpec("get_commit_diff", "Diff of the failing commit against its parent.", {}, get_commit_diff))
    reg.register(ToolSpec("check_package_mirror",
                          "Package mirror state at failure time as seen from a healthy reference agent: reachability, "
                          "sync status, auth, and whether a given package/version is present.",
                          {"package": "str, optional apt/pip package name"}, check_package_mirror))
    reg.register(ToolSpec("check_agent_health", "Build agent health at failure time: disk, memory, DNS, proxy, events.",
                          {}, check_agent_health))
    reg.register(ToolSpec("get_test_history", "Recent pass/fail history of a test on the default branch, and known-flaky flag.",
                          {"test_name": "str"}, get_test_history))
    reg.register(ToolSpec("search_knowledge_base", "Search past incidents and runbooks (RAG). Use an error message as query.",
                          {"query": "str"}, search_knowledge_base))
    return reg
