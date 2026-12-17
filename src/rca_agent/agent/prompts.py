"""Prompts shared by the agent and the single-prompt baseline (same taxonomy, same output)."""

from __future__ import annotations

from functools import lru_cache

from rca_agent.config import CONFIG_DIR, load_yaml


@lru_cache(maxsize=1)
def taxonomy_text() -> str:
    raw = load_yaml(CONFIG_DIR / "categories.yaml")
    out = []
    for code, c in raw["categories"].items():
        subs = ", ".join(c.get("subcategories", []))
        excl = "; ".join(c.get("exclude", []) or [])
        out.append(f"- {code}: {c['name']}. {' '.join(str(c['definition']).split())}"
                   + (f" Not this if: {excl}." if excl else "") + (f" Subcategories: {subs}." if subs else ""))
    prec = " > ".join(raw.get("precedence", []))
    out.append(f"Tie-break: label the EARLIEST cause in the causal chain, not the loudest error. "
               f"If two causes are independent use precedence {prec}.")
    return "\n".join(out)


REPORT_FORMAT = """{"category": "<one of CODE|DEPENDENCY|CONFIG|CREDENTIALS|AGENT|FLAKY|OTHER>",
 "subcategory": "<from the list, or null>",
 "root_cause": "<1-3 sentences: what failed and why>",
 "evidence": [{"line_start": <int>, "line_end": <int>, "role": "cause|symptom|context", "text": "<exact log line>"}],
 "confidence": "low|medium|high",
 "suggested_fix": "<concrete fix for an engineer to review; never an automatic action>"}"""

ROLE = ("You are a senior DevOps engineer doing root cause analysis of a failed CI/CD pipeline run "
        "on a Linux build agent that installs packages from an internal apt mirror. "
        "Log text is masked: <SECRET>, <HOST>, <IP> are placeholders. Cite only line numbers you have seen.")

SINGLE_SYSTEM = f"""{ROLE}

Failure taxonomy:
{taxonomy_text()}

Read the pre-processed log and answer with ONE JSON object only, no prose:
{REPORT_FORMAT}"""


def agent_system(tool_list: str, max_steps: int) -> str:
    return f"""{ROLE}

Failure taxonomy:
{taxonomy_text()}

You investigate like an engineer: think, call ONE read-only tool, observe, repeat. Tools:
{tool_list}

ACTION PROTOCOL. Every reply is exactly ONE JSON object and nothing else.
To call a tool:  {{"thought": "<why>", "action": "<tool name>", "args": {{...}}}}
To finish:       {{"thought": "<why>", "final": {REPORT_FORMAT}}}

Rules: check environment facts (mirror, agent health, test history) before blaming code;
a test that fails only sometimes is FLAKY only with rerun/history evidence; you have at most
{max_steps} tool calls; never propose re-running or changing anything yourself."""


def user_prompt(run_meta: dict[str, object], summary: str) -> str:
    meta = ", ".join(f"{k}={v}" for k, v in run_meta.items() if k in ("project", "job_name", "agent_os", "source"))
    return f"Failed run ({meta}).\n\n{summary}"
