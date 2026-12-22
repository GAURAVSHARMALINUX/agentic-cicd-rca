from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from rca_labels.validator import LabelValidator, load_jsonl

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def validator() -> LabelValidator:
    return LabelValidator(ROOT / "configs")


@pytest.fixture(scope="session")
def examples() -> list[dict[str, Any]]:
    return load_jsonl(ROOT / "examples" / "synthetic_labels.jsonl")


@pytest.fixture
def label(examples: list[dict[str, Any]]) -> dict[str, Any]:
    """A fresh, valid DEPENDENCY label (PUB-ADO-0001) that tests may mutate."""
    return copy.deepcopy(examples[0])
