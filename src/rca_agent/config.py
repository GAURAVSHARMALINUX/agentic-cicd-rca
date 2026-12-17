"""Load YAML settings. Paths are resolved relative to the repository root."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_ROOT / "configs"
DATA_DIR = REPO_ROOT / "data"


def load_yaml(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a mapping at top level")
    return data


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, val in override.items():
        if isinstance(val, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], val)
        else:
            out[key] = val
    return out


def load_settings(override: Path | None = None) -> dict[str, Any]:
    settings = load_yaml(CONFIG_DIR / "settings.yaml")
    if override is not None:
        settings = _deep_merge(settings, load_yaml(override))
    return settings


@lru_cache(maxsize=1)
def default_settings() -> dict[str, Any]:
    return load_settings()
