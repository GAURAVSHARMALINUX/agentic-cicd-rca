from __future__ import annotations

from rca_agent.preprocess.pipeline import cap_summary, preprocess_log

HEADER = ["Log lines: 9000. Failed step: Build.", "Distinct templates: 50. Error templates (count, first line):"]


def _section(n: int) -> list[str]:
    return [f"{i:>5}| step output line {i} " + "y" * 50 for i in range(1, n + 1)]


def test_no_cap_or_short_input_is_unchanged() -> None:
    sec = _section(10)
    full = "\n".join([*HEADER, "Error section (line| text):", *sec])
    assert cap_summary(HEADER, [], sec, None) == (full, None)
    assert cap_summary(HEADER, [], sec, 100_000) == (full, None)


def test_cap_keeps_start_and_end_and_marks_the_cut() -> None:
    sec = _section(400)  # ~30k chars
    tpl = [f"  [1x, L{i}] error template {i}" for i in range(30)]
    text, info = cap_summary(HEADER, tpl, sec, max_tokens=2000, chars_per_token=2.5)
    assert info is not None and info["applied"]
    assert len(text) / 2.5 <= 2000 and info["est_tokens_after"] <= 2000 < info["est_tokens_before"]
    lines = text.split("\n")
    assert lines[:2] == HEADER  # failed step kept
    assert sec[0] in lines and sec[-1] in lines  # earliest error and end of the section kept
    notes = [s for s in lines if "lines cut to fit the context budget" in s]
    assert len(notes) == 1 and f"{info['section_lines_cut']} lines" in notes[0]
    kept = sum(1 for s in sec if s in lines)
    assert kept + info["section_lines_cut"] == len(sec)


def test_very_long_lines_are_clipped() -> None:
    sec = ["    1| " + "z" * 20_000, *_section(5)]
    text, info = cap_summary(HEADER, [], sec, max_tokens=1000, chars_per_token=2.5)
    assert info is not None and info["lines_clipped"] == 1
    assert "[line clipped]" in text and len(text) / 2.5 <= 1000


def test_same_capped_input_for_every_llm_method(run, masker, settings) -> None:
    tight = {**settings, "preprocess": {**settings["preprocess"], "max_input_tokens": 300}}
    pre = preprocess_log(run.raw_log, masker, tight)
    a, b = pre.summary(), pre.summary()
    assert a == b and pre.input_cap is not None and pre.input_cap["applied"]
    loose = preprocess_log(run.raw_log, masker, {**settings, "preprocess": {**settings["preprocess"],
                                                                            "max_input_tokens": None}})
    assert loose.summary() != a and loose.input_cap is None
