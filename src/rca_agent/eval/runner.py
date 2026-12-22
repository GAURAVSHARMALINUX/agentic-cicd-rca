"""Run every method on every run and write per-run CSV, summary Markdown and traces."""

from __future__ import annotations

import csv
import json
from datetime import datetime
from pathlib import Path
from statistics import mean
from typing import Any

from rca_agent.eval.metrics import RunScore, confusion, mcnemar_exact, score_run, summarize
from rca_agent.models import failed_diagnosis
from rca_agent.report import to_markdown
from rca_agent.runs import discover_runs
from rca_agent.service import METHODS, RCAService


def run_eval(service: RCAService, runs_dir: Path, out_dir: Path, methods: tuple[str, ...] = METHODS,
             limit: int | None = None) -> tuple[list[RunScore], Path]:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = out_dir / f"eval-{stamp}"
    (out / "reports").mkdir(parents=True, exist_ok=True)
    (out / "traces").mkdir(exist_ok=True)
    runs = [r for r in discover_runs(runs_dir) if r.gold is not None][: limit or None]
    scores: list[RunScore] = []
    capped: dict[tuple[str, str], bool] = {}
    for run in runs:
        pre = service.preprocess(run)  # identical input for every method
        pre.summary()  # sets pre.input_cap: was the shared LLM task input shortened for this run?
        cap = pre.input_cap
        for m in methods:
            try:
                d = service.diagnose(run, m, pre)
            except Exception as exc:  # one broken run must not stop the experiment
                d = failed_diagnosis(run.run_id, m, f"{type(exc).__name__}: {exc}")
            gold = run.gold
            assert gold is not None
            scores.append(score_run(d, gold))
            capped[(run.run_id, m)] = bool(cap) and m != "keyword"
            (out / "reports" / f"{run.run_id}.{m}.md").write_text(to_markdown(d), encoding="utf-8")
            with (out / "traces" / f"{run.run_id}.{m}.jsonl").open("w", encoding="utf-8") as fh:
                if cap and m != "keyword":
                    fh.write(json.dumps({"type": "input_capped", **cap}) + "\n")
                for t in d.trace:
                    fh.write(json.dumps(t, default=str) + "\n")
            print(f"{run.run_id:10s} {m:14s} pred={d.report.category.value:12s} gold={gold['category']:12s} "
                  f"{'OK ' if d.report.category.value == gold['category'] else 'XX '} tools={len(d.report.tool_calls)}"
                  + ("  INPUT_CAPPED" if cap and m != "keyword" else "")
                  + (f"  FAILED: {d.error[:120]}" if d.error else ""))
    with (out / "per_run.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=[*scores[0].row(), "input_capped"])
        w.writeheader()
        for s in scores:
            w.writerow({**s.row(), "input_capped": capped.get((s.run_id, s.method), False)})
    provider = getattr(service.llm, "name", "?") if any(m != "keyword" for m in methods) else "n/a"
    (out / "summary.md").write_text(render_summary(scores, provider), encoding="utf-8")
    return scores, out


def render_summary(scores: list[RunScore], model: str) -> str:
    summ = summarize(scores)
    lines = [f"# Evaluation summary ({datetime.now():%Y-%m-%d %H:%M})", "", f"LLM: `{model}`", ""]
    if model == "offline-mock":
        lines += ["> **Offline mock LLM.** These numbers only check that the pipeline works end to end. "
                  "They are NOT LLM results and must not be reported in the dissertation.", ""]
    cols = ["n", "failed_runs", "category_accuracy", "macro_f1", "subcategory_accuracy", "evidence_hit_rate", "root_cause_recall",
            "mean_seconds", "mean_llm_calls", "mean_tokens", "mean_cost_usd", "mean_tool_calls"]
    lines.append("_failed_runs: the method could not finish (e.g. LLM call aborted); scored as wrong, not dropped._")
    lines.append("")
    lines.append("| method | " + " | ".join(cols) + " |")
    lines.append("|---" * (len(cols) + 1) + "|")
    for m, v in summ.items():
        cells = [f"{v[c]:.0f}" if c in ("n", "failed_runs") else f"{v[c]:.4f}" if "cost" in c else f"{v[c]:.2f}" for c in cols]
        lines.append(f"| {m} | " + " | ".join(cells) + " |")
    human = [s.human_minutes for s in scores if s.human_minutes is not None]
    if human:
        n_runs = len({s.run_id for s in scores})
        lines += ["", f"Manual diagnosis time from labels: mean {mean(human):.1f} min over {n_runs} runs "
                      "(synthetic placeholders for SYN-* runs)."]
    methods = list(summ)
    if "agent" in methods:
        lines += ["", "## Paired comparison (exact McNemar on category correctness)", ""]
        by: dict[str, dict[str, bool]] = {}
        for s in scores:
            by.setdefault(s.method, {})[s.run_id] = s.category_correct
        ids = sorted(by["agent"])
        for m in methods:
            if m == "agent":
                continue
            a = [by["agent"][i] for i in ids]
            b = [by[m].get(i, False) for i in ids]
            n01, n10, p = mcnemar_exact(a, b)
            lines.append(f"- agent vs {m}: agent-only correct={n01}, {m}-only correct={n10}, p={p:.3f}")
    for m in methods:
        cm: dict[str, Any] = confusion(scores, m)
        cats = [c for c in cm if any(cm[c].values()) or any(cm[g][c] for g in cm)]
        lines += ["", f"## Confusion matrix: {m} (rows = gold)", "", "| gold \\ pred | " + " | ".join(cats) + " |",
                  "|---" * (len(cats) + 1) + "|"]
        for g in cats:
            lines.append(f"| {g} | " + " | ".join(str(cm[g][p]) for p in cats) + " |")
    lines += ["", "## Per run", "", "| run | gold | " + " | ".join(methods) + " |", "|---" * (len(methods) + 2) + "|"]
    for rid in sorted({s.run_id for s in scores}):
        row = {s.method: s for s in scores if s.run_id == rid}
        gold = next(iter(row.values())).gold_category
        cells = [f"{row[m].pred_category}{' ✓' if row[m].category_correct else ' ✗'}" for m in methods if m in row]
        lines.append(f"| {rid} | {gold} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"
