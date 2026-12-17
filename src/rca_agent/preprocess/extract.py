"""Find the failed step and the error section of an Azure DevOps / GitHub Actions log."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Lines that usually mark an error. Order does not matter; any match counts.
ERROR_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p)
    for p in (
        r"##\[error\]",
        r"^::error",
        r"^\s*(E|W): ",  # apt
        r"^Err:\d+ ",  # apt fetch error
        r"(?i)\b(error|fatal|exception|traceback)\b[:\s]",
        r"(?i)\bFAILED\b",
        r"(?i)exit(ed)? (with )?code '?[1-9]\d*",
        r"(?i)no space left|out of memory|unauthori[sz]ed|forbidden|denied",
        r"(?i)assert(ion)?",
        r"(?i)timed? ?out",
    )
)
# Lines that look like errors but are not (reduce noise in the section).
IGNORE_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p)
    for p in (
        r"(?i)0 errors?",
        r"(?i)--ignore-errors|errorlevel|onerror|error_reporting",
        r"(?i)continueOnError",
    )
)
STEP_HEADER = re.compile(r"##\[section\]Starting: (?P<name>.+)$|^##\[group\]Run (?P<gha>.+)$")


@dataclass
class ErrorSection:
    failed_step: str
    error_lines: list[int]  # 1-based line numbers that matched an error pattern
    lines: list[tuple[int, str]] = field(default_factory=list)  # (lineno, text) incl. context

    def render(self) -> str:
        out: list[str] = []
        prev = 0
        for no, text in self.lines:
            if prev and no != prev + 1:
                out.append("   ...")
            out.append(f"{no:>5}| {strip_ts(text)}")
            prev = no
        return "\n".join(out)


_TS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z\s?")


def strip_ts(text: str) -> str:
    return _TS.sub("", text)


def is_error_line(text: str) -> bool:
    text = strip_ts(text)
    if any(p.search(text) for p in IGNORE_PATTERNS):
        return False
    return any(p.search(text) for p in ERROR_PATTERNS)


def extract_error_section(lines: list[str], context: int = 6, max_lines: int = 120) -> ErrorSection:
    """Return error lines with +/- ``context`` lines, merged, capped at ``max_lines``.

    When the cap is hit, the *earliest* error windows are kept, because the labelling guide
    asks for the earliest causal error, not the loudest one.
    """
    step_at: list[str] = []
    current = "<unknown>"
    for text in lines:
        m = STEP_HEADER.search(text)
        if m:
            current = (m.group("name") or m.group("gha") or current).strip()
        step_at.append(current)

    err = [i + 1 for i, t in enumerate(lines) if is_error_line(t)]
    failed_step = step_at[err[0] - 1] if err else (step_at[-1] if step_at else "<unknown>")

    keep: set[int] = set()
    for no in err:
        window = set(range(max(1, no - context), min(len(lines), no + context) + 1))
        if len(keep | window) > max_lines:
            break
        keep |= window
    if not err and lines:  # no explicit error: fall back to the log tail
        keep = set(range(max(1, len(lines) - max_lines + 1), len(lines) + 1))
    selected = [(no, lines[no - 1]) for no in sorted(keep)]
    return ErrorSection(failed_step=failed_step, error_lines=err, lines=selected)
