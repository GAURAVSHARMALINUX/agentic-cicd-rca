"""Baseline 1: rule/keyword log matcher (no LLM, no tools).

Scores the pre-processed error section with weighted regex rules from
configs/keyword_rules.yaml. Represents what a team gets from grep-style alerting rules.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from pathlib import Path

from rca_agent.config import CONFIG_DIR, load_yaml
from rca_agent.models import PRECEDENCE, Category, Diagnosis, Evidence, RCAReport, Usage
from rca_agent.preprocess.pipeline import PreprocessedLog

GENERIC_FIX: dict[Category, str] = {
    Category.CODE: "Inspect the failing source/test change in the commit and fix the code.",
    Category.DEPENDENCY: "Check the package mirror sync state and the requested package version; pin or wait for sync.",
    Category.CONFIG: "Correct the pipeline YAML / variable / task input referenced in the error.",
    Category.CREDENTIALS: "Renew or rotate the expired token / service connection and update the secret.",
    Category.AGENT: "Clean up or recycle the build agent (disk, memory, DNS/proxy) and rerun.",
    Category.FLAKY: "Quarantine or stabilise the intermittent test; confirm by rerun.",
    Category.OTHER: "Escalate to DevOps with the error section attached.",
}


@dataclass(frozen=True)
class Rule:
    category: Category
    pattern: re.Pattern[str]
    weight: float


def load_rules(path: Path | None = None) -> list[Rule]:
    raw = load_yaml(path or CONFIG_DIR / "keyword_rules.yaml")
    rules: list[Rule] = []
    for cat, items in (raw.get("rules") or {}).items():
        for it in items:
            rules.append(Rule(Category(cat), re.compile(it["pattern"]), float(it.get("weight", 1))))
    return rules


def score_lines(rules: list[Rule], lines: list[tuple[int, str]]) -> tuple[dict[Category, float], dict[Category, list[int]]]:
    """Each rule counts once per category (avoids one repeated line dominating)."""
    scores: dict[Category, float] = {c: 0.0 for c in Category}
    hits: dict[Category, list[int]] = {c: [] for c in Category}
    for rule in rules:
        matched = [no for no, text in lines if rule.pattern.search(text)]
        if matched:
            scores[rule.category] += rule.weight
            hits[rule.category].extend(matched)
    for c in hits:
        hits[c] = sorted(set(hits[c]))
    return scores, hits


def pick(scores: dict[Category, float]) -> tuple[Category, float]:
    best = max(scores.values())
    if best <= 0:
        return Category.OTHER, 0.0
    tied = [c for c in PRECEDENCE if scores[c] == best]
    total = sum(scores.values())
    return tied[0], best / total if total else 0.0


class KeywordMatcher:
    method = "keyword"

    def __init__(self, rules: list[Rule] | None = None) -> None:
        self.rules = rules if rules is not None else load_rules()

    def diagnose(self, run_id: str, pre: PreprocessedLog) -> Diagnosis:
        t0 = time.perf_counter()
        scores, hits = score_lines(self.rules, pre.section.lines)
        cat, share = pick(scores)
        lines = hits.get(cat, [])[:3] or pre.section.error_lines[:1]
        evidence = [Evidence(line_start=n, line_end=n, role="cause", text=pre.masked_lines[n - 1]) for n in lines]
        first = evidence[0].text.strip() if evidence else "no error line found"
        report = RCAReport(
            run_id=run_id,
            method=self.method,
            category=cat,
            root_cause=f"Keyword rules point to {cat.value}; first matching line: {first[:300]}",
            evidence=evidence,
            confidence="medium" if share >= 0.6 else "low",
            suggested_fix=GENERIC_FIX[cat],
        )
        usage = Usage(wall_seconds=time.perf_counter() - t0)
        return Diagnosis(report=report, usage=usage, trace=[{"scores": {c.value: s for c, s in scores.items() if s}}])
