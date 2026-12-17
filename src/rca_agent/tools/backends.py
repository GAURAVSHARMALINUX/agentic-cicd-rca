"""Where tool data comes from.

ReplayBackend reads observations recorded at failure time (snapshot.json + files in the run
folder). This makes every experiment reproducible: the agent sees the mirror and agent state
*as it was when the run failed*, not as it is today (a known evaluation risk for past runs).

LiveBackend is a stub that documents the read-only endpoints a production version would call.
It is not used in the PoC.
"""

from __future__ import annotations

from typing import Any, Protocol

from rca_agent.runs import RunCase


class ToolBackend(Protocol):
    def log_lines(self) -> list[str]: ...
    def pipeline_yaml(self) -> str | None: ...
    def commit_diff(self) -> str | None: ...
    def mirror_state(self) -> dict[str, Any] | None: ...
    def agent_health(self) -> dict[str, Any] | None: ...
    def test_history(self) -> dict[str, Any] | None: ...


class ReplayBackend:
    def __init__(self, run: RunCase, masked_lines: list[str]) -> None:
        self.run = run
        self._lines = masked_lines
        self._snap = run.snapshot

    def log_lines(self) -> list[str]:
        return self._lines

    def pipeline_yaml(self) -> str | None:
        return self.run.pipeline_yaml

    def commit_diff(self) -> str | None:
        return self.run.commit_diff

    def mirror_state(self) -> dict[str, Any] | None:
        return self._snap.get("mirror")

    def agent_health(self) -> dict[str, Any] | None:
        return self._snap.get("agent")

    def test_history(self) -> dict[str, Any] | None:
        return self._snap.get("tests")


class LiveBackend:  # pragma: no cover - documentation stub
    """Read-only sources for a later live integration (GET requests only):

    - log_lines:     Azure DevOps REST  GET _apis/build/builds/{id}/logs/{logId}
    - pipeline_yaml: Azure DevOps REST  GET _apis/git/repositories/{repo}/items?path=azure-pipelines.yml&versionDescriptor=<sha>
    - commit_diff:   Azure DevOps REST  GET _apis/git/repositories/{repo}/diffs/commits
    - mirror_state:  HTTP HEAD/GET on <mirror>/dists/<suite>/InRelease and Packages.gz from a reference agent
    - agent_health:  agent capabilities API + a read-only probe (df, free, getent hosts <mirror>)
    - test_history:  Azure DevOps Test Analytics  GET _apis/test/resultsbybuild / flaky-test API
    """

    def __init__(self, *_: Any, **__: Any) -> None:
        raise NotImplementedError("Live mode is out of scope for the mid-sem PoC; use replay mode.")
