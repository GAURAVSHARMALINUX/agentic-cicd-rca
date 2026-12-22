from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from rca_labels.cli import validate_main
from rca_labels.validator import LabelValidator, load_jsonl

Label = dict[str, Any]


def kinds(issues: list[Any]) -> set[str]:
    return {i.kind for i in issues}


def paths(issues: list[Any]) -> set[str]:
    return {i.path for i in issues}


def test_all_synthetic_examples_valid(validator: LabelValidator, examples: list[Label]) -> None:
    assert len(examples) == 6
    assert validator.validate_many(examples) == []


def test_examples_cover_every_category_but_other(examples: list[Label]) -> None:
    assert {e["category"] for e in examples} == {"CODE", "DEPENDENCY", "CONFIG", "CREDENTIALS", "AGENT", "FLAKY"}


@pytest.mark.parametrize("field", ["category", "root_cause", "evidence", "confidence", "masking"])
def test_missing_required_field_is_schema_error(validator: LabelValidator, label: Label, field: str) -> None:
    del label[field]
    issues = validator.validate(label)
    assert kinds(issues) == {"schema"}


def test_unknown_category_rejected(validator: LabelValidator, label: Label) -> None:
    label["category"] = "NETWORK"
    assert kinds(validator.validate(label)) == {"schema"}


def test_unmasked_flag_rejected(validator: LabelValidator, label: Label) -> None:
    label["masking"]["secrets_masked"] = False
    assert "/masking/secrets_masked" in paths(validator.validate(label))


def test_short_root_cause_rejected(validator: LabelValidator, label: Label) -> None:
    label["root_cause"] = "mirror broke"
    assert "/root_cause" in paths(validator.validate(label))


def test_run_id_prefix_must_match_source(validator: LabelValidator, label: Label) -> None:
    label["run_id"] = "PUB-GHA-0009"
    assert "/run_id" in paths(validator.validate(label))


def test_evidence_beyond_log_length(validator: LabelValidator, label: Label) -> None:
    label["evidence"][0]["line_end"] = label["run"]["log_line_count"] + 1
    assert "/evidence/0" in paths(validator.validate(label))


def test_evidence_reversed_range(validator: LabelValidator, label: Label) -> None:
    label["evidence"][0]["line_start"] = 500
    label["evidence"][0]["line_end"] = 499
    assert "/evidence/0" in paths(validator.validate(label))


def test_evidence_needs_a_cause_line(validator: LabelValidator, label: Label) -> None:
    for ev in label["evidence"]:
        ev["role"] = "symptom"
    assert "/evidence" in paths(validator.validate(label))


def test_flaky_requires_rerun_or_history(validator: LabelValidator, label: Label) -> None:
    label["category"] = "FLAKY"
    label["subcategory"] = "unknown"
    issues = validator.validate(label)
    assert "/confirmation/method" in paths(issues)


def test_high_confidence_needs_confirmation(validator: LabelValidator, label: Label) -> None:
    label["confidence"] = "high"
    assert "/confidence" in paths(validator.validate(label))


def test_confirmation_reference_required(validator: LabelValidator, label: Label) -> None:
    label["confirmation"] = {"method": "fix_commit"}
    assert "/confirmation/reference" in paths(validator.validate(label))


def test_subcategory_must_belong_to_category(validator: LabelValidator, label: Label) -> None:
    label["subcategory"] = "disk_full"
    assert "/subcategory" in paths(validator.validate(label))


def test_secondary_must_differ_from_primary(validator: LabelValidator, label: Label) -> None:
    label["secondary_categories"] = ["DEPENDENCY"]
    assert "/secondary_categories" in paths(validator.validate(label))


def test_other_requires_note(validator: LabelValidator, label: Label) -> None:
    label["category"] = "OTHER"
    del label["subcategory"]
    assert "/annotation/notes" in paths(validator.validate(label))
    label["annotation"]["notes"] = "Log truncated before the failing step."
    assert validator.validate(label) == []


def test_public_run_needs_url(validator: LabelValidator, label: Label) -> None:
    del label["run"]["run_url"]
    assert "/run/run_url" in paths(validator.validate(label))


def test_internal_run_must_not_have_url(validator: LabelValidator, label: Label) -> None:
    label["source"] = "internal_ado"
    label["run_id"] = "INT-0001"
    assert "/run/run_url" in paths(validator.validate(label))


@pytest.mark.parametrize(
    "leak",
    [
        "token ghp_abcdefghijklmnopqrstuvwxyz0123",
        "Authorization: Bearer abcdefghijklmnop1234",
        "git clone https://bot:hunter2@example.org/repo.git",
        "password=SuperSecret1",
        "-----BEGIN RSA PRIVATE KEY-----",
        "Could not connect to 10.20.30.40:80",
        "Failed to fetch http://apt-mirror.corp/ubuntu",
        "AKIAABCDEFGHIJKLMNOP",
    ],
)
def test_privacy_scanner_flags_leaks(validator: LabelValidator, label: Label, leak: str) -> None:
    label["evidence"][0]["text"] = leak
    assert "privacy" in kinds(validator.validate(label))


@pytest.mark.parametrize("ok", ["token=<SECRET>", "http://<HOST>/ubuntu", "password: <SECRET>"])
def test_privacy_scanner_accepts_placeholders(validator: LabelValidator, label: Label, ok: str) -> None:
    label["evidence"][0]["text"] = ok
    assert validator.validate(label) == []


@pytest.mark.parametrize(
    ("candidates", "expected"),
    [
        ({"CODE", "AGENT"}, "AGENT"),
        ({"CONFIG", "CREDENTIALS"}, "CREDENTIALS"),
        ({"FLAKY", "CODE"}, "CODE"),
        ({"DEPENDENCY", "CONFIG", "CODE"}, "DEPENDENCY"),
    ],
)
def test_precedence_tie_break(validator: LabelValidator, candidates: set[str], expected: str) -> None:
    assert validator.resolve_primary(candidates) == expected


def test_precedence_rejects_unknown(validator: LabelValidator) -> None:
    with pytest.raises(ValueError):
        validator.resolve_primary({"NETWORK"})


def test_duplicate_run_ids(validator: LabelValidator, label: Label) -> None:
    issues = validator.validate_many([label, label])
    assert any("duplicate" in i.message for i in issues)


def test_load_jsonl_rejects_bad_json(tmp_path: Path) -> None:
    f = tmp_path / "bad.jsonl"
    f.write_text("{not json}\n")
    with pytest.raises(ValueError, match="bad.jsonl:1"):
        load_jsonl(f)


def test_cli_exit_codes(tmp_path: Path, examples: list[Label]) -> None:
    root = Path(__file__).resolve().parents[1]
    assert validate_main([str(root / "examples" / "synthetic_labels.jsonl")]) == 0
    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"run_id": "X"}\n')
    assert validate_main([str(bad)]) == 1
