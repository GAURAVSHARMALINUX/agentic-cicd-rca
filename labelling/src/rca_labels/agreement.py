"""Inter-annotator agreement: Cohen's kappa, weighted kappa and evidence overlap."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence

CONFIDENCE_ORDER: tuple[str, ...] = ("low", "medium", "high")


def _check(a: Sequence[str], b: Sequence[str]) -> None:
    if len(a) != len(b):
        raise ValueError("rater sequences must have equal length")
    if not a:
        raise ValueError("need at least one item")


def cohen_kappa(a: Sequence[str], b: Sequence[str]) -> float:
    """Cohen (1960) kappa for two raters on nominal labels.

    Returns 1.0 when both raters use a single identical label throughout
    (expected agreement is 1, kappa is undefined; perfect agreement is reported).
    """
    _check(a, b)
    n = len(a)
    p_o = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    p_e = sum(ca[k] * cb[k] for k in ca.keys() | cb.keys()) / (n * n)
    if p_e == 1.0:
        return 1.0
    return (p_o - p_e) / (1.0 - p_e)


def weighted_kappa(
    a: Sequence[str],
    b: Sequence[str],
    order: Sequence[str] = CONFIDENCE_ORDER,
    weights: str = "linear",
) -> float:
    """Cohen (1968) weighted kappa for ordinal labels such as confidence."""
    _check(a, b)
    if weights not in ("linear", "quadratic"):
        raise ValueError("weights must be 'linear' or 'quadratic'")
    idx = {lab: i for i, lab in enumerate(order)}
    missing = (set(a) | set(b)) - idx.keys()
    if missing:
        raise ValueError(f"labels not in order: {sorted(missing)}")
    k, n = len(order), len(a)
    power = 1 if weights == "linear" else 2

    def w(i: int, j: int) -> float:
        return (abs(i - j) / (k - 1)) ** power if k > 1 else 0.0

    ca = Counter(idx[x] for x in a)
    cb = Counter(idx[y] for y in b)
    observed = sum(w(idx[x], idx[y]) for x, y in zip(a, b)) / n
    expected = sum(ca[i] * cb[j] * w(i, j) for i in range(k) for j in range(k)) / (n * n)
    if expected == 0.0:
        return 1.0
    return 1.0 - observed / expected


def landis_koch(kappa: float) -> str:
    """Verbal band from Landis & Koch (1977)."""
    if kappa < 0:
        return "poor"
    for upper, band in ((0.20, "slight"), (0.40, "fair"), (0.60, "moderate"), (0.80, "substantial")):
        if kappa <= upper:
            return band
    return "almost perfect"


def evidence_lines(evidence: Sequence[dict[str, object]], roles: frozenset[str] = frozenset({"cause"})) -> set[int]:
    lines: set[int] = set()
    for ev in evidence:
        if ev["role"] in roles:
            start, end = int(str(ev["line_start"])), int(str(ev["line_end"]))
            lines.update(range(start, end + 1))
    return lines


def evidence_jaccard(
    ev_a: Sequence[dict[str, object]],
    ev_b: Sequence[dict[str, object]],
    roles: frozenset[str] = frozenset({"cause"}),
) -> float:
    """Jaccard overlap of the log lines two annotators marked as evidence."""
    la, lb = evidence_lines(ev_a, roles), evidence_lines(ev_b, roles)
    if not la and not lb:
        return 1.0
    return len(la & lb) / len(la | lb)


def confusion(a: Sequence[str], b: Sequence[str]) -> dict[tuple[str, str], int]:
    _check(a, b)
    return dict(Counter(zip(a, b)))
