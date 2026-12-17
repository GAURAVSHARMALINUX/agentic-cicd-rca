"""Command line entry point: `cicd-rca diagnose | eval | preprocess | kb`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from rca_agent.config import DATA_DIR, REPO_ROOT, load_settings
from rca_agent.report import teams_payload_json, to_markdown
from rca_agent.runs import RunCase
from rca_agent.service import METHODS, RCAService


def _service(args: argparse.Namespace) -> RCAService:
    return RCAService(load_settings(args.config), provider=args.provider)


def cmd_preprocess(args: argparse.Namespace) -> int:
    svc = _service(args)
    run = RunCase.load(Path(args.run))
    pre = svc.preprocess(run)
    print(f"Masked: {pre.masked_counts or 'nothing'}")
    print(f"Lines: {pre.line_count} -> Drain templates: {len(pre.templates)} "
          f"-> error templates: {len(pre.error_templates)}; error section: {len(pre.section.lines)} lines\n")
    print(pre.summary())
    return 0


def cmd_diagnose(args: argparse.Namespace) -> int:
    svc = _service(args)
    run = RunCase.load(Path(args.run))
    methods = METHODS if args.method == "all" else (args.method,)
    pre = svc.preprocess(run)
    for m in methods:
        d = svc.diagnose(run, m, pre)
        print(to_markdown(d))
        if args.trace and d.trace:
            print("\n<details><summary>trace</summary>\n")
            for t in d.trace:
                print("    " + json.dumps(t, default=str)[:400])
            print("\n</details>")
        if args.teams_dry_run:
            print("\nTeams payload (dry run, not sent):\n" + teams_payload_json(d))
        print()
    gold = run.gold
    if gold:
        print(f"_Gold label: {gold['category']} / {gold.get('subcategory')}: {gold['root_cause']}_")
    return 0


def cmd_eval(args: argparse.Namespace) -> int:
    from rca_agent.eval.runner import run_eval

    svc = _service(args)
    methods = tuple(args.methods.split(",")) if args.methods else METHODS
    _, out = run_eval(svc, Path(args.runs), Path(args.out), methods, args.limit)
    print(f"\nWrote {out}/summary.md")
    print((out / "summary.md").read_text(encoding="utf-8"))
    return 0


def cmd_kb(args: argparse.Namespace) -> int:
    svc = _service(args)
    for doc, s in svc.kb.search(args.query, top_k=args.k):
        print(f"{s:6.2f}  [{doc.doc_id}] {doc.category:12s} {doc.title}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="cicd-rca", description=__doc__)
    ap.add_argument("--config", type=Path, help="YAML file overriding configs/settings.yaml")
    ap.add_argument("--provider", choices=["offline-mock", "anthropic", "ollama"],
                    help="override llm.provider (default from configs/settings.yaml: ollama)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("preprocess", help="show masking, Drain templates and the error section of one run")
    p.add_argument("run", help="run folder, e.g. data/runs/SYN-0003")
    p.set_defaults(fn=cmd_preprocess)

    d = sub.add_parser("diagnose", help="diagnose one run")
    d.add_argument("run")
    d.add_argument("--method", choices=[*METHODS, "all"], default="agent")
    d.add_argument("--trace", action="store_true", help="print the ReAct trace")
    d.add_argument("--teams-dry-run", action="store_true", help="print the Teams card payload (not sent)")
    d.set_defaults(fn=cmd_diagnose)

    e = sub.add_parser("eval", help="run all methods on all labelled runs")
    e.add_argument("--runs", default=str(DATA_DIR / "runs"))
    e.add_argument("--out", default=str(REPO_ROOT / "results"))
    e.add_argument("--methods", help=f"comma list from {','.join(METHODS)}")
    e.add_argument("--limit", type=int)
    e.set_defaults(fn=cmd_eval)

    k = sub.add_parser("kb", help="query the knowledge base")
    k.add_argument("query")
    k.add_argument("-k", type=int, default=3)
    k.set_defaults(fn=cmd_kb)

    args = ap.parse_args(argv)
    return int(args.fn(args))


if __name__ == "__main__":
    sys.exit(main())
