"""Regex-based secret and hostname masking.

Masking is applied to every text that can reach an LLM (logs, pipeline YAML, diffs, tool
outputs). Line count is preserved so that evidence line numbers stay valid.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from rca_agent.config import CONFIG_DIR, load_yaml

SECRET = "<SECRET>"
HOST = "<HOST>"
IP = "<IP>"


@dataclass
class Masker:
    secret_patterns: dict[str, re.Pattern[str]]
    host_patterns: dict[str, re.Pattern[str]]
    counts: dict[str, int] = field(default_factory=dict)

    @classmethod
    def from_config(cls, path: Path | None = None) -> Masker:
        raw = load_yaml(path or CONFIG_DIR / "masking.yaml")
        secrets = {k: re.compile(v) for k, v in (raw.get("secret_patterns") or {}).items()}
        hosts = {k: re.compile(v) for k, v in (raw.get("hostname_patterns") or {}).items()}
        return cls(secrets, hosts)

    def _sub(self, name: str, pattern: re.Pattern[str], placeholder: str, text: str) -> str:
        def repl(m: re.Match[str]) -> str:
            self.counts[name] = self.counts.get(name, 0) + 1
            whole = m.group(0)
            newlines = "\n" * whole.count("\n")  # keep line numbering stable
            if "secret" in pattern.groupindex and m.group("secret") is not None:
                s, e = m.span("secret")
                s -= m.start()
                e -= m.start()
                inner = whole[s:e]
                return whole[:s] + placeholder + "\n" * inner.count("\n") + whole[e:]
            return placeholder + newlines

        return pattern.sub(repl, text)

    def mask(self, text: str) -> str:
        for name, pat in self.secret_patterns.items():
            text = self._sub(name, pat, SECRET, text)
        for name, pat in self.host_patterns.items():
            text = self._sub(name, pat, IP if "ip" in name else HOST, text)
        return text

    def leaks(self, text: str) -> list[str]:
        """Names of secret patterns that still match (should be empty after mask())."""
        return [n for n, p in self.secret_patterns.items() if p.search(text)]
