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

    max_input_tokens: int | None = None  # cap for the LLM task input (shared by single-prompt and agent)
    chars_per_token: float = 2.5
    input_cap: dict[str, Any] | None = None  # set by summary() when the cap was applied

    def summary(self, max_templates: int = 25) -> str:
        """Compact text for the LLM: failed step, error templates, error section.

        If ``max_input_tokens`` is set and the text is longer, it is shortened the same way for
        every LLM method (see :func:`cap_summary`); ``input_cap`` then describes what was cut.
        """
        header = [
            f"Log lines: {self.line_count}. Failed step: {self.section.failed_step}.",
            f"Distinct templates: {len(self.templates)}. Error templates (count, first line):",
        ]
        templates = [f"  [{t.count}x, L{t.first_line}] {t.template}" for t in self.error_templates[:max_templates]]
        section = self.section.render().split("\n")  # [""] when empty, as before
        text, info = cap_summary(header, templates, section, self.max_input_tokens, self.chars_per_token)
        self.input_cap = info
        return text


CUT_NOTE = "   [... {n} lines cut to fit the context budget ...]"
MAX_LINE_CHARS = 400  # one very long log line must not eat the budget
_CLIP = " [line clipped]"


def _join(header: list[str], templates: list[str], section: list[str]) -> str:
    return "\n".join([*header, *templates, "Error section (line| text):", *section])


def cap_summary(header: list[str], templates: list[str], section: list[str], max_tokens: int | None,
                chars_per_token: float = 2.5) -> tuple[str, dict[str, Any] | None]:
    """Fit the task input into ``max_tokens`` (estimated from characters).

    Order of cuts: clip single lines longer than MAX_LINE_CHARS; keep error templates up to a
    third of the budget; then keep the start of the error section (earliest errors, which the
    labelling guide treats as the cause) and its end (where the failed step stops), and replace
    the middle by a ``[... N lines cut to fit the context budget ...]`` note.
    """
    full = _join(header, templates, section)
    if max_tokens is None or len(full) / chars_per_token <= max_tokens:
        return full, None
    budget = int(max_tokens * chars_per_token)

    def clip(s: str) -> str:
        return s if len(s) <= MAX_LINE_CHARS else s[:MAX_LINE_CHARS] + _CLIP

    clipped = sum(1 for s in templates + section if len(s) > MAX_LINE_CHARS)
    tpl = [clip(s) for s in templates]
    sec = [clip(s) for s in section]
    kept_tpl: list[str] = []
    used = 0
    for s in tpl:
        if used + len(s) + 1 > budget // 3:
            break
        kept_tpl.append(s)
        used += len(s) + 1
    room = budget - len(_join(header, kept_tpl, [])) - len(CUT_NOTE) - 20
    cut = 0
    if sum(len(s) + 1 for s in sec) <= room:
        kept_sec = sec
    else:
        head: list[str] = []
        tail: list[str] = []
        h_room = int(room * 0.6)
        t_room = room - h_room
        i, j = 0, len(sec) - 1
        while i <= j and len(sec[i]) + 1 <= h_room:
            head.append(sec[i])
            h_room -= len(sec[i]) + 1
            i += 1
        while j >= i and len(sec[j]) + 1 <= t_room:
            tail.insert(0, sec[j])
            t_room -= len(sec[j]) + 1
            j -= 1
        cut = j - i + 1
        kept_sec = [*head, CUT_NOTE.format(n=cut), *tail] if cut else [*head, *tail]
    text = _join(header, kept_tpl, kept_sec)
    info: dict[str, Any] = {
        "applied": True, "max_input_tokens": max_tokens,
        "est_tokens_before": round(len(full) / chars_per_token), "est_tokens_after": round(len(text) / chars_per_token),
        "section_lines_cut": cut, "templates_dropped": len(templates) - len(kept_tpl), "lines_clipped": clipped}
    return text, info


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
    cap = cfg.get("max_input_tokens")
    return PreprocessedLog(lines, section, templates, error_templates, dict(masker.counts),
                           max_input_tokens=int(cap) if cap else None,
                           chars_per_token=float(cfg.get("chars_per_token", 2.5)))
