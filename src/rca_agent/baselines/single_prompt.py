"""Baseline 2: single-prompt LLM. Same model, same pre-processing, same taxonomy, no tools/RAG."""

from __future__ import annotations

import time
from typing import Any

from rca_agent.agent.prompts import SINGLE_SYSTEM, user_prompt
from rca_agent.llm.base import LLM, LLMError, cost_usd, extract_json
from rca_agent.models import Category, Diagnosis, RCAReport, Usage, failed_diagnosis
from rca_agent.postprocess import finalize_report
from rca_agent.preprocess.pipeline import PreprocessedLog


class SinglePromptBaseline:
    method = "single_prompt"

    def __init__(self, llm: LLM, settings: dict[str, Any]) -> None:
        self.llm = llm
        self.settings = settings

    def diagnose(self, run_id: str, run_meta: dict[str, Any], pre: PreprocessedLog) -> Diagnosis:
        t0 = time.perf_counter()
        usage = Usage()
        try:
            r = self.llm.chat(SINGLE_SYSTEM, [{"role": "user", "content": user_prompt(run_meta, pre.summary())}])
        except LLMError as exc:
            usage.wall_seconds = time.perf_counter() - t0
            return failed_diagnosis(run_id, self.method, f"LLM call failed: {exc}", usage)
        usage.add(r.input_tokens, r.output_tokens, r.seconds)
        usage.cost_usd = cost_usd(self.settings, r.model, r.input_tokens, r.output_tokens)
        try:
            report = finalize_report(extract_json(r.text), run_id, self.method, pre)
        except LLMError:
            report = RCAReport(run_id=run_id, method=self.method, category=Category.OTHER,
                               root_cause="Model reply was not valid JSON.", confidence="low")
        usage.wall_seconds = time.perf_counter() - t0
        return Diagnosis(report=report, usage=usage, trace=[{"type": "single", "reply": r.text[:1500]}])
