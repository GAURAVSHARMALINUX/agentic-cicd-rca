"""Structural (JSON Schema) and semantic validation of RCA labels."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Iterator

import yaml
from jsonschema import Draft202012Validator

CONFIG_DIR = Path(__file__).resolve().parents[2] / "configs"

RUN_ID_PREFIX = {
    "public_ado": "PUB-ADO-",
    "public_gha": "PUB-GHA-",
    "logchunks": "LC-",
    "internal_ado": "INT-",
}
FLAKY_METHODS = frozenset({"rerun_passed", "known_flaky_history"})

Label = dict[str, Any]


@dataclass(frozen=True, slots=True)
class Issue:
    """One validation problem. ``path`` is a JSON-pointer-like location."""

    run_id: str
    path: str
    message: str
    kind: str = "semantic"  # "schema" | "semantic" | "privacy"

    def __str__(self) -> str:
        return f"[{self.kind}] {self.run_id} {self.path}: {self.message}"


def load_jsonl(path: Path) -> list[Label]:
    """Read one label per line; blank lines and lines starting with '#' are skipped."""
    labels: list[Label] = []
    with path.open(encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, start=1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            try:
                obj = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{lineno}: invalid JSON: {exc}") from exc
            if not isinstance(obj, dict):
                raise ValueError(f"{path}:{lineno}: expected a JSON object")
            labels.append(obj)
    return labels


def _load_patterns(path: Path) -> dict[str, re.Pattern[str]]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    patterns: dict[str, re.Pattern[str]] = {}
    for group in ("secret_patterns", "hostname_patterns"):
        for name, expr in (raw.get(group) or {}).items():
            patterns[f"{group.split('_')[0]}:{name}"] = re.compile(expr)
    return patterns


class LabelValidator:
    """Validates labels against the JSON Schema plus rules that JSON Schema cannot express."""

    def __init__(self, config_dir: Path = CONFIG_DIR) -> None:
        schema = json.loads((config_dir / "label_schema.json").read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        self._schema = Draft202012Validator(schema)
        taxonomy = yaml.safe_load((config_dir / "categories.yaml").read_text(encoding="utf-8"))
        self.categories: dict[str, Any] = taxonomy["categories"]
        self.precedence: list[str] = taxonomy["precedence"]
        self._patterns = _load_patterns(config_dir / "masking_patterns.yaml")

    # ------------------------------------------------------------------ public API
    def validate(self, label: Label) -> list[Issue]:
        run_id = str(label.get("run_id", "<missing run_id>"))
        issues = [
            Issue(run_id, "/" + "/".join(str(p) for p in err.absolute_path), err.message, "schema")
            for err in sorted(self._schema.iter_errors(label), key=lambda e: list(e.absolute_path))
        ]
        if issues:  # semantic rules assume a structurally valid object
            return issues
        return list(self._semantic(label, run_id)) + list(self._privacy(label, run_id))

    def validate_many(self, labels: Iterable[Label]) -> list[Issue]:
        issues: list[Issue] = []
        seen: set[str] = set()
        for label in labels:
            issues.extend(self.validate(label))
            rid = str(label.get("run_id"))
            if rid in seen:
                issues.append(Issue(rid, "/run_id", "duplicate run_id in file"))
            seen.add(rid)
        return issues

    def resolve_primary(self, candidates: Iterable[str]) -> str:
        """Tie-break rule 2: pick the highest-precedence category among independent causes."""
        cands = set(candidates)
        if not cands:
            raise ValueError("no candidate categories")
        unknown = cands - set(self.precedence)
        if unknown:
            raise ValueError(f"unknown categories: {sorted(unknown)}")
        return min(cands, key=self.precedence.index)

    # ------------------------------------------------------------------ rules
    def _semantic(self, label: Label, rid: str) -> Iterator[Issue]:
        source: str = label["source"]
        run: dict[str, Any] = label["run"]
        category: str = label["category"]
        method: str = label["confirmation"]["method"]

        if not rid.startswith(RUN_ID_PREFIX[source]):
            yield Issue(rid, "/run_id", f"prefix must be {RUN_ID_PREFIX[source]!r} for source {source!r}")

        if source == "internal_ado":
            if "run_url" in run:
                yield Issue(rid, "/run/run_url", "internal runs must not store a URL")
            if not label["masking"]["hostnames_masked"]:
                yield Issue(rid, "/masking/hostnames_masked", "internal runs must have hostnames masked")
        elif source in ("public_ado", "public_gha") and "run_url" not in run:
            yield Issue(rid, "/run/run_url", "public runs need run_url for reproducibility")

        sub = label.get("subcategory")
        if sub is not None and sub not in self.categories[category].get("subcategories", []):
            yield Issue(rid, "/subcategory", f"{sub!r} is not a subcategory of {category}")

        if category in label.get("secondary_categories", []):
            yield Issue(rid, "/secondary_categories", "must not repeat the primary category")

        if category == "FLAKY" and method not in FLAKY_METHODS:
            yield Issue(rid, "/confirmation/method", f"FLAKY needs one of {sorted(FLAKY_METHODS)}")

        if category == "OTHER" and not label["annotation"].get("notes", "").strip():
            yield Issue(rid, "/annotation/notes", "OTHER needs a note explaining why")

        if label["confidence"] == "high" and method == "annotator_judgement":
            yield Issue(rid, "/confidence", "high confidence needs external confirmation")

        if method != "annotator_judgement" and not label["confirmation"].get("reference"):
            yield Issue(rid, "/confirmation/reference", f"method {method!r} needs a reference")

        n_lines: int = run["log_line_count"]
        roles = set()
        for i, ev in enumerate(label["evidence"]):
            roles.add(ev["role"])
            if ev["line_end"] < ev["line_start"]:
                yield Issue(rid, f"/evidence/{i}", "line_end is before line_start")
            if ev["line_end"] > n_lines:
                yield Issue(rid, f"/evidence/{i}", f"line_end {ev['line_end']} > log_line_count {n_lines}")
        if "cause" not in roles and category != "OTHER":
            yield Issue(rid, "/evidence", "at least one evidence item must have role 'cause'")

    def _privacy(self, label: Label, rid: str) -> Iterator[Issue]:
        fields: list[tuple[str, str]] = [("/root_cause", label["root_cause"])]
        if "suggested_fix" in label:
            fields.append(("/suggested_fix", label["suggested_fix"]))
        fields += [(f"/evidence/{i}/text", ev["text"]) for i, ev in enumerate(label["evidence"])]
        for path, text in fields:
            for name, pattern in self._patterns.items():
                if pattern.search(text):
                    yield Issue(rid, path, f"possible unmasked value ({name})", "privacy")
