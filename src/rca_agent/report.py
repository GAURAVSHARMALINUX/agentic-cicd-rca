"""Render an RCA report for engineers (Markdown) and a team-chat payload (dry run only).

Posting to Azure DevOps / Teams is not done by the PoC: the payload is printed or saved so the
integration can be demonstrated without credentials. Every suggested fix needs an engineer.
"""

from __future__ import annotations

import json
from typing import Any

from rca_agent.models import Diagnosis


def to_markdown(d: Diagnosis) -> str:
    r = d.report
    lines = [
        f"## RCA report: {r.run_id} ({r.method})",
        "",
        f"**Category:** {r.category.value}" + (f" / {r.subcategory}" if r.subcategory else "")
        + f"  |  **Confidence:** {r.confidence}",
        "",
        f"**Root cause:** {r.root_cause}",
        "",
        "**Evidence (masked log lines):**",
    ]
    for e in r.evidence:
        rng = f"L{e.line_start}" + (f"-{e.line_end}" if e.line_end != e.line_start else "")
        lines.append(f"- `{rng}` ({e.role}) `{e.text.strip()[:240]}`")
    if not r.evidence:
        lines.append("- none")
    lines += ["", f"**Suggested fix (needs engineer approval):** {r.suggested_fix or '-'}"]
    if r.tool_calls:
        lines += ["", f"**Tools used:** {', '.join(r.tool_calls)}"]
    u = d.usage
    lines += ["", f"_LLM calls: {u.llm_calls}, tokens in/out: {u.input_tokens}/{u.output_tokens}, "
              f"cost: ${u.cost_usd:.4f}, time: {u.wall_seconds:.2f}s_"]
    return "\n".join(lines)


def teams_payload(d: Diagnosis) -> dict[str, Any]:
    """Adaptive Card body for a Teams incoming webhook (not sent by the PoC)."""
    r = d.report
    facts = [{"title": "Category", "value": f"{r.category.value} / {r.subcategory or '-'}"},
             {"title": "Confidence", "value": r.confidence}]
    return {
        "type": "message",
        "attachments": [{
            "contentType": "application/vnd.microsoft.card.adaptive",
            "content": {
                "type": "AdaptiveCard", "version": "1.4",
                "body": [
                    {"type": "TextBlock", "weight": "Bolder", "text": f"Pipeline failure RCA: {r.run_id}"},
                    {"type": "FactSet", "facts": facts},
                    {"type": "TextBlock", "wrap": True, "text": r.root_cause},
                    {"type": "TextBlock", "wrap": True, "text": f"Suggested fix (review first): {r.suggested_fix}"},
                ],
            },
        }],
    }


def teams_payload_json(d: Diagnosis) -> str:
    return json.dumps(teams_payload(d), indent=1)
