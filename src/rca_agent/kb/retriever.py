"""Small RAG knowledge base over past incidents and runbooks (Lewis et al., NeurIPS 2020).

PoC choice: Okapi BM25 in pure Python, so it runs on a laptop with no model download and is
fully deterministic. A dense retriever (embeddings + vector DB) can replace it behind the
same ``search()`` interface; the report should compare both (GUESS: planned for W11).

Leakage guard: a document derived from the run under diagnosis is excluded, so the agent
cannot "look up" the answer to a test case. For the real evaluation use a time-based split
(only incidents older than the failed run are visible).
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import yaml

_TOKEN = re.compile(r"[a-z0-9][a-z0-9_.+-]*")
_STOP = frozenset("the a an and or of to in on for is was with by at from this that it be as are".split())


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP and len(t) > 1]


@dataclass
class KBDoc:
    doc_id: str
    title: str
    kind: str  # incident | runbook
    category: str | None
    body: str
    derived_from_run: str | None = None
    tokens: list[str] = field(default_factory=list, repr=False)

    @classmethod
    def from_markdown(cls, path: Path) -> KBDoc:
        text = path.read_text(encoding="utf-8")
        meta: dict[str, object] = {}
        body = text
        if text.startswith("---"):
            _, fm, body = text.split("---", 2)
            meta = yaml.safe_load(fm) or {}
        doc = cls(
            doc_id=str(meta.get("id", path.stem)),
            title=str(meta.get("title", path.stem)),
            kind=str(meta.get("kind", "runbook")),
            category=str(meta["category"]) if meta.get("category") else None,
            body=body.strip(),
            derived_from_run=str(meta["derived_from_run"]) if meta.get("derived_from_run") else None,
        )
        doc.tokens = tokenize(doc.title + " " + doc.body)
        return doc


class KnowledgeBase:
    def __init__(self, docs: list[KBDoc], k1: float = 1.5, b: float = 0.75) -> None:
        self.docs = docs
        self.k1, self.b = k1, b
        self.avgdl = sum(len(d.tokens) for d in docs) / max(1, len(docs))
        df: Counter[str] = Counter()
        for d in docs:
            df.update(set(d.tokens))
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self.tf = [Counter(d.tokens) for d in docs]

    @classmethod
    def from_dir(cls, root: Path) -> KnowledgeBase:
        return cls([KBDoc.from_markdown(p) for p in sorted(root.glob("**/*.md"))])

    def search(self, query: str, top_k: int = 3, exclude_run: str | None = None) -> list[tuple[KBDoc, float]]:
        q = tokenize(query)
        scored: list[tuple[KBDoc, float]] = []
        for doc, tf in zip(self.docs, self.tf):
            if exclude_run and doc.derived_from_run == exclude_run:
                continue
            dl = len(doc.tokens)
            s = 0.0
            for t in q:
                f = tf.get(t, 0)
                if f:
                    s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / self.avgdl))
            if s > 0:
                scored.append((doc, s))
        scored.sort(key=lambda x: (-x[1], x[0].doc_id))
        return scored[:top_k]
