"""Turn a model's JSON into a validated RCAReport and ground its evidence in the real log."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import ValidationError

from rca_agent.models import Category, Evidence, RCAReport
from rca_agent.preprocess.pipeline import PreprocessedLog


def _ground(ev: list[Any], pre: PreprocessedLog) -> list[Evidence]:
    """Keep evidence whose line numbers exist; replace text with the real (masked) log line(s).

    This stops a model from 'quoting' lines that are not in the log.
    """
    n = pre.line_count
    out: list[Evidence] = []
    for item in ev[:20]:
        if not isinstance(item, dict):
            continue
        try:
            s = int(item.get("line_start", 0))
            e = int(item.get("line_end", s))
        except (TypeError, ValueError):
            continue
        if not 1 <= s <= n:
            continue
        e = min(max(e, s), n, s + 10)
        raw_role = item.get("role")
        role: Literal["cause", "symptom", "context"] = raw_role if raw_role in ("symptom", "context") else "cause"
        text = "\n".join(pre.masked_lines[s - 1 : e])
        out.append(Evidence(line_start=s, line_end=e, role=role, text=text))
    return out


def finalize_report(obj: dict[str, Any], run_id: str, method: str, pre: PreprocessedLog,
                    tool_calls: list[str] | None = None) -> RCAReport:
    data = {
        "run_id": run_id,
        "method": method,
        "category": obj.get("category", "OTHER"),
        "subcategory": obj.get("subcategory") or None,
        "root_cause": str(obj.get("root_cause") or "No root cause given."),
        "evidence": _ground(obj.get("evidence") or [], pre),
        "confidence": obj.get("confidence", "low"),
        "suggested_fix": str(obj.get("suggested_fix") or ""),
        "tool_calls": tool_calls or [],
    }
    try:
        return RCAReport.model_validate(data)
    except ValidationError:
        data["category"] = Category.OTHER
        data["confidence"] = "low"
        return RCAReport.model_validate(data)
