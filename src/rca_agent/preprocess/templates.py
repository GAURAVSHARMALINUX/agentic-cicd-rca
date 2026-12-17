"""Drain log-template mining (He et al., ICWS 2017) via the drain3 library.

Used to compress a long log into a short list of distinct templates with counts, so the
LLM sees the *shape* of the log instead of thousands of repeated lines.
"""

from __future__ import annotations

from dataclasses import dataclass

from drain3 import TemplateMiner
from drain3.masking import MaskingInstruction
from drain3.template_miner_config import TemplateMinerConfig

_TIMESTAMP = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z\s+"


@dataclass(frozen=True)
class Template:
    cluster_id: int
    template: str
    count: int
    first_line: int


def _miner(sim_th: float, depth: int) -> TemplateMiner:
    cfg = TemplateMinerConfig()
    cfg.profiling_enabled = False
    cfg.drain_sim_th = sim_th
    cfg.drain_depth = depth
    cfg.masking_instructions = [
        MaskingInstruction(r"\b[0-9a-f]{7,40}\b", "HEX"),
        MaskingInstruction(r"\b\d+(\.\d+)+\b", "VER"),
        MaskingInstruction(r"\b\d+\b", "NUM"),
    ]
    return TemplateMiner(config=cfg)


def strip_timestamp(line: str) -> str:
    import re

    return re.sub(_TIMESTAMP, "", line)


def mine_templates(lines: list[str], sim_th: float = 0.4, depth: int = 4) -> tuple[list[Template], list[int]]:
    """Return (templates sorted by first occurrence, cluster id per line)."""
    tm = _miner(sim_th, depth)
    first: dict[int, int] = {}
    per_line: list[int] = []
    for no, raw in enumerate(lines, start=1):
        text = strip_timestamp(raw).strip() or "<empty>"
        res = tm.add_log_message(text)
        cid = int(res["cluster_id"])
        first.setdefault(cid, no)
        per_line.append(cid)
    templates = [
        Template(c.cluster_id, c.get_template(), c.size, first[c.cluster_id]) for c in tm.drain.clusters
    ]
    templates.sort(key=lambda t: t.first_line)
    return templates, per_line
