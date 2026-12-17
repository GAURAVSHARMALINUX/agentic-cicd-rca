from __future__ import annotations

from rca_agent.preprocess.extract import extract_error_section
from rca_agent.preprocess.masking import Masker
from rca_agent.preprocess.pipeline import preprocess_log
from rca_agent.preprocess.templates import mine_templates


def test_masks_secrets_and_hosts(masker: Masker) -> None:
    raw = ("token=abcd1234efgh\nAuthorization: Bearer eyJhbGciOiJIUzI1NiJ9.abcdefghijkl\n"
           "fetch http://ci:hunter22@pkg-mirror.build.internal/ubuntu from 10.1.2.3\n"
           "key ghp_" + "A" * 36 + "\n")
    out = masker.mask(raw)
    assert "abcd1234efgh" not in out and "token=<SECRET>" in out
    assert "eyJhbGci" not in out and "hunter22" not in out
    assert "ghp_" not in out and "10.1.2.3" not in out and "build.internal" not in out
    assert out.count("\n") == raw.count("\n")
    assert masker.leaks(out) == []


def test_private_key_block_keeps_line_count(masker: Masker) -> None:
    raw = "a\n-----BEGIN RSA PRIVATE KEY-----\nMIIB\nxyz\n-----END RSA PRIVATE KEY-----\nb\n"
    out = masker.mask(raw)
    assert "MIIB" not in out
    assert out.splitlines()[0] == "a" and out.splitlines()[5] == "b"


def test_error_section_finds_failed_step_and_earliest_error() -> None:
    lines = ["##[section]Starting: Install deps", "ok", "E: Unable to locate package libx",
             "##[section]Starting: Build"] + ["noise"] * 50 + ["src/a.c:1:2: error: boom", "##[error]Bash exited with code '2'."]
    sec = extract_error_section(lines, context=1, max_lines=4)
    assert sec.failed_step == "Install deps"
    assert sec.error_lines[0] == 3
    kept = [n for n, _ in sec.lines]
    assert 3 in kept and 55 not in kept  # cap keeps the earliest window


def test_drain_compresses_repeated_lines() -> None:
    lines = [f"Unpacking libpkg{i} (1.{i}.0-1) ..." for i in range(200)] + ["E: Hash Sum mismatch"]
    templates, per_line = mine_templates(lines)
    assert len(templates) <= 3
    assert len(per_line) == 201


def test_preprocess_on_synthetic_run_masks_everything(masker: Masker, runs_dir, settings) -> None:
    from rca_agent.runs import RunCase

    run = RunCase.load(runs_dir / "SYN-0005")
    pre = preprocess_log(run.raw_log, masker, settings)
    text = "\n".join(pre.masked_lines)
    assert "s3cr3tPassw0rdX" not in text and "10.20.30.40" not in text and "build.internal" not in text
    assert pre.line_count == len(run.raw_log.splitlines())
    assert pre.section.failed_step == "Install build deps"
    assert len(pre.templates) < pre.line_count / 3
