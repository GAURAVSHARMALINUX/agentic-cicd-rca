"""Build (or rebuild) the public evaluation set in data/public/ from the manifest and the label specs.

Inputs, all in the repository:
  data/public/manifest.csv            which runs are in the set (org/project, build id, job, timeline id)
  data/public/draft_label_specs.json  draft label per run: category, root cause, fix, and the regexes
                                       that locate each evidence line in the masked log

Steps:
  1. Azure DevOps runs: download again with scripts/fetch_public_ado_logs.py (selection mode),
     unless --no-fetch is given (then the existing masked logs are reused).
  2. LogChunks runs: copy the listed Travis CI logs from the extracted LogChunks archive
     (https://zenodo.org/records/3632351, file LogChunks.zip) and mask them the same way.
  3. Draft labels: evidence line numbers are computed from the regexes (first or last match),
     never typed by hand. Confidence is capped at "medium" when the only confirmation is the
     annotator's judgement (schema rule). Writes label.json per run, labels_draft.jsonl and the
     manifest with the draft category columns.

Usage:
  python scripts/build_public_dataset.py --logchunks C:/data/LogChunks            # full rebuild
  python scripts/build_public_dataset.py --logchunks C:/data/LogChunks --no-fetch # labels only

Every label written here is a DRAFT ("label_status": "draft_needs_review") until the annotator
has reviewed it (see docs/DATASET.md).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from rca_agent.preprocess.masking import Masker  # noqa: E402

import fetch_public_ado_logs as fetch  # noqa: E402

DATA = ROOT / "data" / "public"
LOGCHUNKS_URL = "https://zenodo.org/records/3632351"
ANNOTATED_AT = "2026-12-21T22:00:00+05:30"
NOTE = (
    "DRAFT label proposed from the log only (assistant-drafted); NEEDS REVIEW by the annotator before use as gold. "
    "minutes_spent is a placeholder (0) until the annotator times their own diagnosis."
)
ID_COLS = ["run_id", "source", "ado_project", "build_id", "job_name", "timeline_id"]
MANIFEST_COLS = ["run_id", "source", "ado_project", "pipeline", "build_id", "job_name", "timeline_id", "run_url",
                 "category", "subcategory", "confidence", "label_status"]


def find_line(lines: list[str], regex: str, which: str) -> int | None:
    pattern = re.compile(regex)
    hits = [i for i, line in enumerate(lines) if pattern.search(line)]
    if not hits:
        return None
    return hits[0] if which == "first" else hits[-1]


def make_label(spec: dict[str, Any], source: str, meta: dict[str, Any], body: str,
               reference: str) -> tuple[dict[str, Any], list[str]]:
    lines = body.splitlines()
    evidence: list[dict[str, Any]] = []
    missing: list[str] = []
    for ev in spec["evidence"]:
        i = find_line(lines, ev["regex"], ev["match"])
        if i is None:
            missing.append(ev["regex"])
            continue
        evidence.append({"line_start": i + 1, "line_end": i + 1, "role": ev["role"], "text": lines[i].strip()[:2000]})
    run: dict[str, Any] = {
        "project": meta["project"], "job_name": meta["job_name"], "failed_step": meta.get("failed_step") or "(unknown)",
        "log_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(), "log_line_count": len(lines),
        "agent_os": "linux",
    }
    if meta.get("run_url"):
        run["run_url"] = meta["run_url"]
    sha = meta.get("commit_sha") or ""
    if re.fullmatch(r"[0-9a-f]{7,40}", sha):
        run["commit_sha"] = sha
    confidence = spec["confidence"]
    if confidence == "high" and spec["confirmation"] == "annotator_judgement":
        confidence = "medium"  # schema rule: high needs external confirmation (rerun, fix commit, engineer)
    confirmation: dict[str, Any] = {"method": spec["confirmation"]}
    if reference:
        confirmation["reference"] = reference
    label: dict[str, Any] = {
        "schema_version": "0.1.0", "run_id": spec["run_id"], "source": source, "run": run,
        "category": spec["category"], "subcategory": spec["subcategory"], "root_cause": spec["root_cause"],
        "suggested_fix": spec["suggested_fix"], "evidence": evidence, "confidence": confidence,
        "confirmation": confirmation,
        "annotation": {"annotator_id": "A90", "annotated_at": ANNOTATED_AT, "minutes_spent": 0, "round": "pilot",
                       "notes": NOTE},
        "masking": {"secrets_masked": True, "hostnames_masked": True},
    }
    if spec["secondary_categories"]:
        label["secondary_categories"] = spec["secondary_categories"]
    return label, missing


def write_json(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--logchunks", type=Path, required=True,
                    help="folder of the extracted LogChunks archive (contains logs/)")
    ap.add_argument("--no-fetch", action="store_true", help="reuse the masked Azure DevOps logs already in data/public")
    args = ap.parse_args()

    specs = json.loads((DATA / "draft_label_specs.json").read_text(encoding="utf-8"))
    with open(DATA / "manifest.csv", newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    ado_rows = [r for r in rows if r["source"] == "public_ado"]

    if not args.no_fetch:
        tmp = DATA / "_selection.csv"
        with open(tmp, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=ID_COLS, extrasaction="ignore")
            w.writeheader()
            w.writerows(ado_rows)
        subprocess.run([sys.executable, str(ROOT / "scripts" / "fetch_public_ado_logs.py"), "selection", str(tmp),
                        "--out", str(DATA)], check=False)
        tmp.unlink()

    problems: list[str] = []
    labels: list[dict[str, Any]] = []
    out_rows: list[dict[str, str]] = []

    for spec in specs["public_ado"]:
        d = DATA / spec["run_id"]
        if not (d / "log.txt").exists():
            problems.append(f"{spec['run_id']}: log not fetched (Azure DevOps retention may have deleted it)")
            continue
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        body = (d / "log.txt").read_text(encoding="utf-8")
        reference = ""
        if spec["confirmation"] == "rerun_passed":
            reference = (f"{meta['run_url']} (job '{meta['job_name']}' failed on attempt 1, "
                         "passed on rerun of the same commit)")
        label, missing = make_label(spec, "public_ado", meta, body, reference)
        if missing:
            problems.append(f"{spec['run_id']}: evidence regex not found {missing}")
        meta["label_status"] = "draft_needs_review"
        meta["pool_id"] = spec["pool_id"]
        write_json(d / "meta.json", meta)
        write_json(d / "label.json", label)
        labels.append(label)
        out_rows.append({"run_id": spec["run_id"], "source": "public_ado", "ado_project": meta["ado_project"],
                         "pipeline": meta["pipeline"], "build_id": str(meta["build_id"]), "job_name": meta["job_name"],
                         "timeline_id": next((r["timeline_id"] for r in ado_rows if r["run_id"] == spec["run_id"]), ""),
                         "run_url": meta["run_url"], "category": label["category"],
                         "subcategory": label["subcategory"], "confidence": label["confidence"]})

    masker = Masker.from_config()
    for spec in specs["logchunks"]:
        d = DATA / spec["run_id"]
        d.mkdir(parents=True, exist_ok=True)
        raw = (args.logchunks / "logs" / spec["logchunks_path"]).read_text(encoding="utf-8", errors="replace")
        body = fetch.mask_identity(masker.mask(raw.replace("\r\n", "\n").rstrip("\n") + "\n"), set())
        (d / "log.txt").write_text(body, encoding="utf-8", newline="\n")
        build_id = Path(spec["logchunks_path"]).stem
        meta = {"run_id": spec["run_id"], "source": "logchunks", "synthetic": False, "project": spec["project"],
                "job_name": "travis-ci job", "failed_step": "", "run_url": LOGCHUNKS_URL,
                "logchunks_path": "LogChunks/logs/" + spec["logchunks_path"], "travis_build_id": build_id,
                "agent_os": "linux", "label_status": "draft_needs_review",
                "note": "LogChunks (Brandt et al., MSR 2020), CC BY 4.0. Travis CI log, no tool state."}
        write_json(d / "meta.json", meta)
        label, missing = make_label(spec, "logchunks", meta, body, "LogChunks chunk for build " + build_id)
        if missing:
            problems.append(f"{spec['run_id']}: evidence regex not found {missing}")
        write_json(d / "label.json", label)
        labels.append(label)
        out_rows.append({"run_id": spec["run_id"], "source": "logchunks", "ado_project": "",
                         "pipeline": spec["project"], "build_id": build_id, "job_name": "", "timeline_id": "",
                         "run_url": LOGCHUNKS_URL, "category": label["category"],
                         "subcategory": label["subcategory"], "confidence": label["confidence"]})

    with open(DATA / "manifest.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=MANIFEST_COLS)
        w.writeheader()
        for r in out_rows:
            w.writerow({**r, "label_status": "draft_needs_review"})
    with open(DATA / "labels_draft.jsonl", "w", encoding="utf-8", newline="\n") as fh:
        for label in labels:
            fh.write(json.dumps(label, ensure_ascii=False) + "\n")
    print(f"labels: {len(labels)}")
    print("\n".join(problems) or "no problems")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
