from __future__ import annotations

import pytest

from rca_agent.config import DATA_DIR
from rca_agent.kb.retriever import KBDoc, KnowledgeBase
from rca_agent.preprocess.masking import Masker
from rca_agent.tools.backends import ReplayBackend
from rca_agent.tools.registry import ToolRegistry, ToolSpec, build_registry


@pytest.fixture(scope="module")
def kb() -> KnowledgeBase:
    return KnowledgeBase.from_dir(DATA_DIR / "kb")


def test_kb_ranks_relevant_runbook(kb: KnowledgeBase) -> None:
    top = kb.search("Temporary failure resolving mirror host", top_k=1)[0][0]
    assert top.category == "AGENT"


def test_kb_leakage_guard(kb: KnowledgeBase) -> None:
    q = "Hash Sum mismatch libfoo-dev sync"
    assert any(d.doc_id == "INC-031" for d, _ in kb.search(q, top_k=5))
    assert all(d.doc_id != "INC-031" for d, _ in kb.search(q, top_k=5, exclude_run="SYN-0001"))


def test_registry_refuses_write_tools(masker: Masker) -> None:
    reg = ToolRegistry(masker)
    with pytest.raises(ValueError):
        reg.register(ToolSpec("rerun_pipeline", "x", {}, lambda: "", read_only=False))


def test_tools_mask_and_truncate(masker: Masker, run, kb: KnowledgeBase) -> None:
    lines = masker.mask(run.raw_log).splitlines()
    reg = build_registry(ReplayBackend(run, lines), kb, masker, run.run_id, max_chars=200)
    assert set(reg.names) >= {"search_log", "check_package_mirror", "check_agent_health", "search_knowledge_base"}
    out = reg.call("search_log", {"pattern": "Temporary failure"})
    assert "build.internal" not in out and "<HOST>" in out
    assert len(reg.call("read_log_lines", {"start": 1, "end": 80})) <= 200 + 40
    assert reg.call("nope").startswith("ERROR: unknown tool")
    assert '"dns_ok": false' in reg.call("check_agent_health")
    assert reg.call("search_log", {"pattern": "("}).startswith("ERROR")  # bad regex is an observation


def test_kbdoc_parses_front_matter(tmp_path) -> None:
    p = tmp_path / "x.md"
    p.write_text("---\nid: X1\ntitle: t\nkind: incident\ncategory: AGENT\nderived_from_run: SYN-0009\n---\nbody text")
    d = KBDoc.from_markdown(p)
    assert (d.doc_id, d.category, d.derived_from_run) == ("X1", "AGENT", "SYN-0009")
