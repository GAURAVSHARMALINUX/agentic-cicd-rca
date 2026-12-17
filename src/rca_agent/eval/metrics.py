"""Evaluation metrics. All methods are scored on the same runs against the same gold labels.

Metrics (per run, then aggregated per method):
  category_correct     predicted category == gold category
  subcategory_correct  predicted subcategory == gold subcategory (only if category correct)
  evidence_hit         any predicted evidence line overlaps a gold *cause* line
  root_cause_recall    share of gold root-cause content words found in the predicted root cause
                       (crude lexical proxy; an LLM-as-a-judge score, Zheng et al. 2023, is planned
                       for W11 and must be validated against engineer ratings)
  wall_seconds, llm_calls, input/output tokens, cost_usd
Paired comparison: exact McNemar test on category correctness (small n => exact binomial).
"""

from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass
from statistics import mean
from typing import Any

from rca_agent.models import Category, Diagnosis

_WORD = re.compile(r"[a-z][a-z0-9_.-]{2,}")
_STOP = frozenset("the and was for from that this with not are its but all any job run".split())


def _content_words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOP}


@dataclass
class RunScore:
    run_id: str
    method: str
    gold_category: str
    pred_category: str
    category_correct: bool
    subcategory_correct: bool
    evidence_hit: bool
    root_cause_recall: float
    confidence: str
    wall_seconds: float
    llm_calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    tool_calls: int
    human_minutes: float | None
    failed: bool = False

    def row(self) -> dict[str, Any]:
        return asdict(self)


def score_run(d: Diagnosis, gold: dict[str, Any]) -> RunScore:
    r = d.report
    cat_ok = r.category.value == gold["category"]
    sub_ok = cat_ok and bool(r.subcategory) and r.subcategory == gold.get("subcategory")
    gold_lines: set[int] = set()
    for e in gold.get("evidence", []):
        if e.get("role") == "cause":
            gold_lines |= set(range(int(e["line_start"]), int(e["line_end"]) + 1))
    pred_lines: set[int] = set()
    for pe in r.evidence:
        pred_lines |= set(range(pe.line_start, pe.line_end + 1))
    gw = _content_words(gold.get("root_cause", ""))
    pw = _content_words(r.root_cause + " " + " ".join(e.text for e in r.evidence))
    recall = len(gw & pw) / len(gw) if gw else 0.0
    human = gold.get("annotation", {}).get("minutes_spent")
    return RunScore(
        run_id=r.run_id, method=r.method, gold_category=gold["category"], pred_category=r.category.value,
        category_correct=cat_ok, subcategory_correct=sub_ok, evidence_hit=bool(gold_lines & pred_lines),
        root_cause_recall=round(recall, 3), confidence=r.confidence, wall_seconds=round(d.usage.wall_seconds, 4),
        llm_calls=d.usage.llm_calls, input_tokens=d.usage.input_tokens, output_tokens=d.usage.output_tokens,
        cost_usd=round(d.usage.cost_usd, 6), tool_calls=len(r.tool_calls),
        human_minutes=float(human) if human is not None else None,
        failed=d.error is not None,
    )


def macro_f1(scores: list[RunScore]) -> float:
    cats = {s.gold_category for s in scores} | {s.pred_category for s in scores}
    f1s = []
    for c in cats:
        tp = sum(s.gold_category == c and s.pred_category == c for s in scores)
        fp = sum(s.gold_category != c and s.pred_category == c for s in scores)
        fn = sum(s.gold_category == c and s.pred_category != c for s in scores)
        if tp + fp + fn == 0:
            continue
        p = tp / (tp + fp) if tp + fp else 0.0
        rc = tp / (tp + fn) if tp + fn else 0.0
        f1s.append(2 * p * rc / (p + rc) if p + rc else 0.0)
    return mean(f1s) if f1s else 0.0


def mcnemar_exact(a: list[bool], b: list[bool]) -> tuple[int, int, float]:
    """Return (a_only_correct, b_only_correct, two-sided exact p-value)."""
    n01 = sum(x and not y for x, y in zip(a, b))
    n10 = sum(y and not x for x, y in zip(a, b))
    n = n01 + n10
    if n == 0:
        return n01, n10, 1.0
    k = min(n01, n10)
    p = sum(math.comb(n, i) for i in range(k + 1)) / 2**n
    return n01, n10, min(1.0, 2 * p)


def summarize(scores: list[RunScore]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for m in dict.fromkeys(s.method for s in scores):
        ss = [s for s in scores if s.method == m]
        out[m] = {
            "n": len(ss),
            "failed_runs": sum(s.failed for s in ss),
            "category_accuracy": mean(s.category_correct for s in ss),
            "macro_f1": macro_f1(ss),
            "subcategory_accuracy": mean(s.subcategory_correct for s in ss),
            "evidence_hit_rate": mean(s.evidence_hit for s in ss),
            "root_cause_recall": mean(s.root_cause_recall for s in ss),
            "mean_seconds": mean(s.wall_seconds for s in ss),
            "mean_llm_calls": mean(s.llm_calls for s in ss),
            "mean_tokens": mean(s.input_tokens + s.output_tokens for s in ss),
            "mean_cost_usd": mean(s.cost_usd for s in ss),
            "mean_tool_calls": mean(s.tool_calls for s in ss),
        }
    return out


def confusion(scores: list[RunScore], method: str) -> dict[str, dict[str, int]]:
    cats = [c.value for c in Category]
    m = {g: {p: 0 for p in cats} for g in cats}
    for s in scores:
        if s.method == method:
            m[s.gold_category][s.pred_category] += 1
    return m
