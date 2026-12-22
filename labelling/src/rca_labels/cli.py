"""Command-line entry points: ``rca-validate`` and ``rca-agreement``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from statistics import mean

from rca_labels.agreement import cohen_kappa, confusion, evidence_jaccard, landis_koch, weighted_kappa
from rca_labels.validator import CONFIG_DIR, LabelValidator, load_jsonl


def validate_main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Validate RCA label JSONL files.")
    p.add_argument("files", nargs="+", type=Path)
    p.add_argument("--config-dir", type=Path, default=CONFIG_DIR)
    args = p.parse_args(argv)
    validator = LabelValidator(args.config_dir)
    total = 0
    for f in args.files:
        labels = load_jsonl(f)
        issues = validator.validate_many(labels)
        total += len(issues)
        for issue in issues:
            print(f"{f}: {issue}")
        print(f"{f}: {len(labels)} labels, {len(issues)} issues")
    return 1 if total else 0


def agreement_main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Agreement between two annotators' JSONL files.")
    p.add_argument("rater_a", type=Path)
    p.add_argument("rater_b", type=Path)
    args = p.parse_args(argv)
    a = {lab["run_id"]: lab for lab in load_jsonl(args.rater_a)}
    b = {lab["run_id"]: lab for lab in load_jsonl(args.rater_b)}
    common = sorted(a.keys() & b.keys())
    if not common:
        print("no shared run_ids", file=sys.stderr)
        return 2
    cat_a = [a[r]["category"] for r in common]
    cat_b = [b[r]["category"] for r in common]
    k = cohen_kappa(cat_a, cat_b)
    kw = weighted_kappa([a[r]["confidence"] for r in common], [b[r]["confidence"] for r in common])
    jac = mean(evidence_jaccard(a[r]["evidence"], b[r]["evidence"]) for r in common)
    print(f"shared runs: {len(common)}")
    print(f"category kappa: {k:.3f} ({landis_koch(k)})")
    print(f"confidence weighted kappa (linear): {kw:.3f}")
    print(f"mean evidence Jaccard (cause lines): {jac:.3f}")
    print("disagreements:")
    for (x, y), n in sorted(confusion(cat_a, cat_b).items()):
        if x != y:
            print(f"  {x} vs {y}: {n}")
    return 0
