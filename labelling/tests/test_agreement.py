from __future__ import annotations

import json
from pathlib import Path

import pytest

from rca_labels.agreement import cohen_kappa, confusion, evidence_jaccard, landis_koch, weighted_kappa
from rca_labels.cli import agreement_main


def test_kappa_perfect() -> None:
    assert cohen_kappa(["A", "B", "C"], ["A", "B", "C"]) == pytest.approx(1.0)


def test_kappa_hand_computed() -> None:
    # 2x2 table: AA=20, AB=5, BA=10, BB=15 (n=50)
    # p_o = 0.70; p_e = (25*30 + 25*20)/2500 = 0.50; kappa = 0.40
    a = ["A"] * 25 + ["B"] * 25
    b = ["A"] * 20 + ["B"] * 5 + ["A"] * 10 + ["B"] * 15
    assert cohen_kappa(a, b) == pytest.approx(0.40)


def test_kappa_chance_level_is_zero() -> None:
    assert cohen_kappa(["A", "A", "B", "B"], ["A", "B", "A", "B"]) == pytest.approx(0.0)


def test_kappa_single_label_both_raters() -> None:
    assert cohen_kappa(["A", "A"], ["A", "A"]) == 1.0


def test_kappa_length_mismatch() -> None:
    with pytest.raises(ValueError):
        cohen_kappa(["A"], ["A", "B"])


def test_kappa_empty() -> None:
    with pytest.raises(ValueError):
        cohen_kappa([], [])


def test_weighted_kappa_penalises_far_disagreement_more() -> None:
    a = ["low", "medium", "high", "high"]
    near = ["low", "medium", "medium", "high"]
    far = ["low", "medium", "low", "high"]
    assert weighted_kappa(a, near) > weighted_kappa(a, far)


def test_weighted_kappa_perfect_and_bad_label() -> None:
    assert weighted_kappa(["low", "high"], ["low", "high"]) == pytest.approx(1.0)
    with pytest.raises(ValueError):
        weighted_kappa(["low"], ["huge"])


@pytest.mark.parametrize(
    ("k", "band"),
    [(-0.1, "poor"), (0.1, "slight"), (0.3, "fair"), (0.5, "moderate"), (0.7, "substantial"), (0.9, "almost perfect")],
)
def test_landis_koch(k: float, band: str) -> None:
    assert landis_koch(k) == band


def test_evidence_jaccard() -> None:
    a = [{"line_start": 10, "line_end": 13, "role": "cause"}]  # 10..13
    b = [{"line_start": 12, "line_end": 15, "role": "cause"}, {"line_start": 1, "line_end": 1, "role": "context"}]
    assert evidence_jaccard(a, b) == pytest.approx(2 / 6)


def test_confusion() -> None:
    assert confusion(["A", "B"], ["A", "A"]) == {("A", "A"): 1, ("B", "A"): 1}


def test_agreement_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = Path(__file__).resolve().parents[1]
    src = (root / "examples" / "synthetic_labels.jsonl").read_text().splitlines()
    rows = [json.loads(line) for line in src if line and not line.startswith("#")]
    other = [dict(r) for r in rows]
    other[0]["category"] = "AGENT"
    fa, fb = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    fa.write_text("\n".join(json.dumps(r) for r in rows))
    fb.write_text("\n".join(json.dumps(r) for r in other))
    assert agreement_main([str(fa), str(fb)]) == 0
    out = capsys.readouterr().out
    assert "shared runs: 6" in out and "DEPENDENCY vs AGENT: 1" in out
