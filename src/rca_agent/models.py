"""Shared data models. The RCA report mirrors the fields of the labelling schema v0.1."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class Category(StrEnum):
    CODE = "CODE"
    DEPENDENCY = "DEPENDENCY"
    CONFIG = "CONFIG"
    CREDENTIALS = "CREDENTIALS"
    AGENT = "AGENT"
    FLAKY = "FLAKY"
    OTHER = "OTHER"


# Tie-break precedence from labelling-schema/configs/categories.yaml (environment before code).
PRECEDENCE: tuple[Category, ...] = (
    Category.CREDENTIALS,
    Category.AGENT,
    Category.DEPENDENCY,
    Category.CONFIG,
    Category.CODE,
    Category.FLAKY,
    Category.OTHER,
)

Confidence = Literal["low", "medium", "high"]


class Evidence(BaseModel):
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
    role: Literal["cause", "symptom", "context"] = "cause"
    text: str = ""


class RCAReport(BaseModel):
    """Structured output of every method (agent and both baselines)."""

    run_id: str
    method: str
    category: Category
    subcategory: str | None = None
    root_cause: str
    evidence: list[Evidence] = Field(default_factory=list)
    confidence: Confidence = "low"
    suggested_fix: str = ""
    tool_calls: list[str] = Field(default_factory=list)

    @field_validator("category", mode="before")
    @classmethod
    def _norm_category(cls, v: object) -> object:
        if isinstance(v, str):
            v = v.strip().upper()
            if v not in Category.__members__:
                return Category.OTHER
        return v

    @field_validator("confidence", mode="before")
    @classmethod
    def _norm_conf(cls, v: object) -> object:
        if isinstance(v, str) and v.strip().lower() in ("low", "medium", "high"):
            return v.strip().lower()
        if isinstance(v, (int, float)):
            return "high" if v >= 0.75 else "medium" if v >= 0.45 else "low"
        return "low"


class Usage(BaseModel):
    """Cost/time accounting for one diagnosis."""

    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    llm_seconds: float = 0.0
    wall_seconds: float = 0.0
    cost_usd: float = 0.0

    def add(self, input_tokens: int, output_tokens: int, seconds: float) -> None:
        self.llm_calls += 1
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        self.llm_seconds += seconds


class Diagnosis(BaseModel):
    report: RCAReport
    usage: Usage
    trace: list[dict[str, object]] = Field(default_factory=list)
    error: str | None = None  # set when the method could not finish (e.g. LLM call failed)


def failed_diagnosis(run_id: str, method: str, error: str, usage: Usage | None = None,
                     trace: list[dict[str, object]] | None = None) -> Diagnosis:
    """A run the method could not finish. Scored as wrong (category OTHER), never dropped."""
    report = RCAReport(run_id=run_id, method=method, category=Category.OTHER,
                       root_cause=f"Diagnosis failed: {error}"[:600], confidence="low")
    return Diagnosis(report=report, usage=usage or Usage(), trace=trace or [], error=error)
