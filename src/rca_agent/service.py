"""Glue: run one method on one failed run, with identical pre-processing for all methods."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from rca_agent.agent.graph import ReActAgent
from rca_agent.baselines.keyword import KeywordMatcher
from rca_agent.baselines.single_prompt import SinglePromptBaseline
from rca_agent.config import DATA_DIR
from rca_agent.kb.retriever import KnowledgeBase
from rca_agent.llm.base import LLM, make_llm
from rca_agent.models import Diagnosis
from rca_agent.preprocess.masking import Masker
from rca_agent.preprocess.pipeline import PreprocessedLog, preprocess_log
from rca_agent.runs import RunCase
from rca_agent.tools.backends import ReplayBackend
from rca_agent.tools.registry import build_registry

METHODS = ("keyword", "single_prompt", "agent")


@dataclass
class RCAService:
    settings: dict[str, Any]
    provider: str | None = None
    kb_dir: str | None = None
    _llm: LLM | None = field(default=None, init=False)
    _kb: KnowledgeBase | None = field(default=None, init=False)

    def __post_init__(self) -> None:
        self.masker = Masker.from_config()

    @property
    def llm(self) -> LLM:
        if self._llm is None:
            self._llm = make_llm(self.settings, self.provider)
        return self._llm

    @property
    def kb(self) -> KnowledgeBase:
        if self._kb is None:
            from pathlib import Path

            self._kb = KnowledgeBase.from_dir(Path(self.kb_dir) if self.kb_dir else DATA_DIR / "kb")
        return self._kb

    def preprocess(self, run: RunCase) -> PreprocessedLog:
        return preprocess_log(run.raw_log, self.masker, self.settings)

    def diagnose(self, run: RunCase, method: str, pre: PreprocessedLog | None = None) -> Diagnosis:
        pre = pre or self.preprocess(run)
        if method == "keyword":
            return KeywordMatcher().diagnose(run.run_id, pre)
        if method == "single_prompt":
            return SinglePromptBaseline(self.llm, self.settings).diagnose(run.run_id, run.meta, pre)
        if method == "agent":
            cfg = self.settings
            tools = build_registry(
                ReplayBackend(run, pre.masked_lines), self.kb, self.masker, run.run_id,
                max_chars=int(cfg.get("agent", {}).get("tool_output_max_chars", 3000)),
                kb_top_k=int(cfg.get("kb", {}).get("top_k", 3)),
            )
            return ReActAgent(self.llm, cfg).diagnose(run.run_id, run.meta, pre, tools)
        raise ValueError(f"unknown method {method!r}; choose from {METHODS}")
