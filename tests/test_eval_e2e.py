from __future__ import annotations

from rca_agent.baselines.keyword import KeywordMatcher
from rca_agent.eval.metrics import mcnemar_exact, score_run
from rca_agent.eval.runner import run_eval
from rca_agent.preprocess.pipeline import preprocess_log
from rca_agent.runs import discover_runs
from rca_agent.service import RCAService


def test_synthetic_labels_point_at_real_lines(runs_dir) -> None:
    runs = discover_runs(runs_dir)
    assert len(runs) >= 12
    for r in runs:
        gold = r.gold
        assert gold and gold["category"] in {"CODE", "DEPENDENCY", "CONFIG", "CREDENTIALS", "AGENT", "FLAKY", "OTHER"}
        lines = r.raw_log.splitlines()
        assert gold["run"]["log_line_count"] == len(lines)
        for e in gold["evidence"]:
            assert lines[e["line_start"] - 1].endswith(e["text"])


def test_keyword_baseline_falls_for_dns_trap(run, masker, settings) -> None:
    pre = preprocess_log(run.raw_log, masker, settings)
    d = KeywordMatcher().diagnose(run.run_id, pre)
    assert d.report.category.value == "DEPENDENCY"  # gold is AGENT: needs tool context
    s = score_run(d, run.gold)
    assert not s.category_correct


def test_mcnemar() -> None:
    assert mcnemar_exact([True] * 5, [True] * 5)[2] == 1.0
    n01, n10, p = mcnemar_exact([True] * 8 + [False] * 2, [False] * 8 + [True] * 2)
    assert (n01, n10) == (8, 2) and 0.1 < p < 0.12


def test_eval_runs_all_methods_offline(tmp_path, runs_dir, settings) -> None:
    svc = RCAService(settings, provider="offline-mock")
    scores, out = run_eval(svc, runs_dir, tmp_path, limit=4)
    assert len(scores) == 12
    assert {s.method for s in scores} == {"keyword", "single_prompt", "agent"}
    summary = (out / "summary.md").read_text()
    assert "NOT LLM results" in summary and "McNemar" in summary
    assert (out / "per_run.csv").exists()


def test_eval_continues_when_a_method_crashes(tmp_path, runs_dir, settings, monkeypatch) -> None:
    svc = RCAService(settings, provider="offline-mock")
    real = svc.diagnose

    def flaky(run, method, pre=None):  # type: ignore[no-untyped-def]
        if run.run_id == "SYN-0002" and method == "agent":
            raise RuntimeError("boom")
        return real(run, method, pre)

    monkeypatch.setattr(svc, "diagnose", flaky)
    scores, out = run_eval(svc, runs_dir, tmp_path, limit=3)
    assert len(scores) == 9
    bad = [s for s in scores if s.failed]
    assert [(s.run_id, s.method) for s in bad] == [("SYN-0002", "agent")]
    assert not bad[0].category_correct
    assert "failed_runs" in (out / "summary.md").read_text()
