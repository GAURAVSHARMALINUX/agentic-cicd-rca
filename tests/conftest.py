from __future__ import annotations

from pathlib import Path

import pytest

from rca_agent.config import DATA_DIR, load_settings
from rca_agent.preprocess.masking import Masker
from rca_agent.runs import RunCase


@pytest.fixture(scope="session")
def settings() -> dict:
    return load_settings()


@pytest.fixture(scope="session")
def masker() -> Masker:
    return Masker.from_config()


@pytest.fixture(scope="session")
def runs_dir() -> Path:
    return DATA_DIR / "runs"


@pytest.fixture
def run(runs_dir: Path) -> RunCase:
    return RunCase.load(runs_dir / "SYN-0003")
