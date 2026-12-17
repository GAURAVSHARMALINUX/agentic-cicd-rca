"""A failed run on disk: masked-on-read log, pipeline YAML, commit diff, tool snapshot, gold label.

Directory layout (one folder per run):
    log.txt        raw job log (synthetic or public; never company logs)
    pipeline.yml   pipeline definition at the failing commit
    commit.diff    diff of the failing commit vs. its parent (optional)
    snapshot.json  recorded read-only tool observations at failure time (replay mode)
    label.json     gold label (subset of labelling schema v0.1) for evaluation only
    meta.json      run metadata (source, project, job, url)
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class RunCase:
    run_id: str
    path: Path
    meta: dict[str, Any]

    @classmethod
    def load(cls, path: Path) -> RunCase:
        meta_file = path / "meta.json"
        meta = json.loads(meta_file.read_text(encoding="utf-8")) if meta_file.exists() else {}
        return cls(run_id=str(meta.get("run_id", path.name)), path=path, meta=meta)

    def _read(self, name: str) -> str | None:
        f = self.path / name
        return f.read_text(encoding="utf-8") if f.exists() else None

    @property
    def raw_log(self) -> str:
        text = self._read("log.txt")
        if text is None:
            raise FileNotFoundError(self.path / "log.txt")
        return text

    @property
    def pipeline_yaml(self) -> str | None:
        return self._read("pipeline.yml")

    @property
    def commit_diff(self) -> str | None:
        return self._read("commit.diff")

    @property
    def snapshot(self) -> dict[str, Any]:
        text = self._read("snapshot.json")
        return json.loads(text) if text else {}

    @property
    def gold(self) -> dict[str, Any] | None:
        """Gold label. Never passed to any method; used by the evaluator only."""
        text = self._read("label.json")
        return json.loads(text) if text else None


def discover_runs(root: Path) -> list[RunCase]:
    return [RunCase.load(p) for p in sorted(root.iterdir()) if (p / "log.txt").exists()]
