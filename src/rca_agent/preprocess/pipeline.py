"""End-to-end pre-processing used by all three methods (so the comparison is fair)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from rca_agent.preprocess.extract import ErrorSection, extract_error_section, is_error_line
from rca_agent.preprocess.masking import Masker
from rca_agent.preprocess.templates import Template, mine_templates


@dataclass
class PreprocessedLog:
    masked_lines: list[str]
    section: ErrorSection
    templates: list[Template]
    error_templates: list[Template]
    masked_counts: dict[str, int]

    @property
    def line_count(self) -> int:
        return len(self.masked_lines)

    def summary(self, max_templates: int = 25) -> str:
        """Compact text for the LLM: failed step, error templates, error section."""
        parts = [
            f"Log lines: {self.line_count}. Failed step: {self.section.failed_step}.",
            f"Distinct templates: {len(self.templates)}. Error templates (count, first line):",
        ]
        for t in self.error_templates[:max_templates]:
            parts.append(f"  [{t.count}x, L{t.first_line}] {t.template}")
        parts.append("Error section (line| text):")
        parts.append(self.section.render())
        return "\n".join(parts)


def preprocess_log(raw: str, masker: Masker, settings: dict[str, Any] | None = None) -> PreprocessedLog:
    cfg = (settings or {}).get("preprocess", {})
    masker.counts.clear()
    masked = masker.mask(raw)
    lines = masked.splitlines()
    section = extract_error_section(
        lines, context=int(cfg.get("context_lines", 6)), max_lines=int(cfg.get("max_section_lines", 120))
    )
    templates, per_line = mine_templates(
        lines, sim_th=float(cfg.get("drain_sim_threshold", 0.4)), depth=int(cfg.get("drain_depth", 4))
    )
    err_ids = {per_line[n - 1] for n in section.error_lines}
    error_templates = [t for t in templates if t.cluster_id in err_ids]
    # sanity: every error template must still describe an error-looking line
    error_templates = [t for t in error_templates if is_error_line(lines[t.first_line - 1])]
    return PreprocessedLog(lines, section, templates, error_templates, dict(masker.counts))
