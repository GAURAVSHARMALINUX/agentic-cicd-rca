"""Download failed Linux job logs from PUBLIC Azure DevOps projects (masked on write).

Public Azure DevOps projects (for example conda-forge/feedstock-builds, dnceng-public/public,
azure-sdk/public) allow anonymous read access to build metadata, timelines and logs, so no token
or account is needed.

Two modes:

  discover   list recent failed builds of one project and save the first failed Linux job of
             each pipeline as a candidate (used to build the candidate pool).
  selection  rebuild exactly the runs listed in a manifest CSV (data/public/manifest.csv). This is
             how the evaluation set is reproduced: the manifest holds every run's URL, build id,
             job name and (for reruns) the timeline id of the failed attempt.

Each run becomes <out>/<run_id>/{log.txt, meta.json}:
    log.txt    masked job log: secrets, private hosts, e-mails, person names and personal
               branch/user handles are replaced; ADO timestamps are stripped; logs longer than --max-log-lines keep the
               head, the failed step's section and the tail (omissions are marked)
    meta.json  provenance: org/project, pipeline, build id, job, failed step, URL, commit

There is no snapshot.json: mirror/agent state was not recorded at failure time, so those tools
answer "no observation recorded" (same limitation as LogChunks). Labels (label.json, schema v0.1)
are added afterwards and stay "needs_review" until the annotator confirms them.

Note: Azure DevOps keeps build logs for a limited retention period, so `selection` can only
rebuild runs that are still retained. The masked logs in data/public/ are the frozen copy.

Usage:
  python scripts/fetch_public_ado_logs.py discover conda-forge/feedstock-builds --max-builds 300 --job-filter "^linux"
  python scripts/fetch_public_ado_logs.py selection data/public/manifest.csv --out data/public
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from rca_agent.preprocess.masking import Masker  # noqa: E402

API_VERSION = "7.0"
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# personal handles that public logs carry in branch names and merge messages
USER_BRANCH = re.compile(r"\b(users|user)/[A-Za-z0-9._-]+/")
MERGE_FROM = re.compile(r"(Merge pull request #\d+ from )[A-Za-z0-9._-]+/")
# git fetch prints every remote branch; branch names often carry people's names or aliases
GIT_REF_LINE = re.compile(r"^(\s*[*+ -] \[new (?:branch|tag|ref)\]\s+)\S+(\s+->\s+)\S+", re.MULTILINE)
LINUX_HINT = re.compile(r"(?i)\b(ubuntu|linux|debian|centos|almalinux|rhel|mariner|azurelinux)\b")
NOT_LINUX = re.compile(r"(?i)(^|[\s_-])(win(dows)?|osx|macos|mac|ios)([\s_.-]|\d|$)")
ADO_TS = re.compile(r"^\ufeff?\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+Z ")
# service identities that appear in requestedFor/requestedBy; never treated as person names
SERVICE_NAMES = ("github", "azure pipelines", "build service", "microsoft.", "dotnet-bot", "dotnet-maestro",
                 "azure-sdk", "conda-forge", "vcpkg", "dependabot", "copilot", "dnceng", "[")


def is_person(name: str) -> bool:
    n = name.strip().lower()
    return len(n) >= 3 and "@" not in n and not any(s in n for s in SERVICE_NAMES)


def people(build: dict[str, Any]) -> set[str]:
    out: set[str] = set()
    for key in ("requestedFor", "requestedBy", "lastChangedBy"):
        who = build.get(key) or {}
        for f in ("displayName", "uniqueName"):
            v = who.get(f)
            if isinstance(v, str) and is_person(v):
                out.add(v)
    for k, v in (build.get("triggerInfo") or {}).items():
        if k.lower().endswith("author") and isinstance(v, str) and is_person(v):
            out.add(v)
    return out


def mask_identity(text: str, names: set[str]) -> str:
    """Remove personal data: e-mails, names of the people who triggered/authored the build,
    personal branch prefixes (users/<alias>/) and merge-message handles. Line count is kept."""
    text = EMAIL.sub("<EMAIL>", text)
    text = GIT_REF_LINE.sub(r"\1<REF>\2<REF>", text)
    text = USER_BRANCH.sub(lambda m: f"{m.group(1)}/<PERSON>/", text)
    text = MERGE_FROM.sub(r"\1<PERSON>/", text)
    for name in sorted(names, key=len, reverse=True):
        text = re.sub(r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])", "<PERSON>", text,
                      flags=re.IGNORECASE)
    return text


HEAD_LINES = 2000
TAIL_LINES = 2000


def _keep(lines: list[str], spans: list[tuple[int, int]]) -> list[str]:
    out: list[str] = []
    last = 0
    for s, e in spans:
        if s > last:
            out.append(f"[... {s - last} log lines omitted by fetch_public_ado_logs.py ...]")
        out.extend(lines[s:e])
        last = e
    if last < len(lines):
        out.append(f"[... {len(lines) - last} log lines omitted by fetch_public_ado_logs.py ...]")
    return out


def clean_log(raw: str, masker: Masker, names: set[str], max_lines: int, failed_step: str = "") -> str:
    """Strip ADO timestamps and mask. A log longer than max_lines keeps its first lines, the end of
    the failed step's section (where the error is) and the last lines; omitted parts are marked."""
    lines = [ADO_TS.sub("", ln) for ln in raw.splitlines()]
    if len(lines) > max_lines:
        n = len(lines)
        end = n
        if failed_step:
            start = next((i for i, ln in enumerate(lines) if ln.startswith("##[section]Starting: " + failed_step)), None)
            if start is not None:
                end = next((i + 1 for i in range(start, n) if lines[i].startswith("##[section]Finishing: " + failed_step)), n)
        budget = max_lines - HEAD_LINES - TAIL_LINES - 3
        spans = sorted({(0, HEAD_LINES), (max(HEAD_LINES, end - budget), end), (max(end, n - TAIL_LINES), n)})
        merged: list[tuple[int, int]] = []
        for s_, e_ in spans:
            if merged and s_ <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], e_))
            elif e_ > s_:
                merged.append((s_, e_))
        lines = _keep(lines, merged)
    return mask_identity(masker.mask("\n".join(lines) + "\n"), names)


class Ado:
    def __init__(self, project: str, http: httpx.Client) -> None:
        self.project = project
        self.base = f"https://dev.azure.com/{project}/_apis/build"
        self.http = http

    def get(self, path: str, **params: Any) -> Any:
        r = self.http.get(f"{self.base}/{path}", params={"api-version": API_VERSION, **params})
        r.raise_for_status()
        return r.json()

    def failed_builds(self, limit: int) -> list[dict[str, Any]]:
        builds: list[dict[str, Any]] = []
        token: str | None = None
        while len(builds) < limit:  # page with the continuation token
            params: dict[str, Any] = {"api-version": API_VERSION, "resultFilter": "failed",
                                      "queryOrder": "finishTimeDescending", "$top": min(500, limit - len(builds))}
            if token:
                params["continuationToken"] = token
            resp = self.http.get(f"{self.base}/builds", params=params)
            resp.raise_for_status()
            builds += resp.json()["value"]
            token = resp.headers.get("x-ms-continuationtoken")
            if not token:
                break
        return builds


def write_run(out: Path, run_id: str, ado: Ado, build: dict[str, Any], records: list[dict[str, Any]],
              job: dict[str, Any], masker: Masker, max_lines: int, extra: dict[str, Any]) -> Path:
    names = people(build)
    failed_task = next((r for r in records if r.get("parentId") == job["id"] and r.get("type") == "Task"
                        and r.get("result") == "failed"), {})
    raw = ado.http.get(job["log"]["url"]).text
    body = clean_log(raw, masker, names, max_lines, failed_task.get("name", ""))
    d = out / run_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "log.txt").write_text(body, encoding="utf-8", newline="\n")
    meta = {
        "run_id": run_id, "source": "public_ado", "synthetic": False,
        "project": (build.get("repository") or {}).get("id") or build["definition"]["name"],
        "ado_project": ado.project, "pipeline": build["definition"]["name"], "build_id": build["id"],
        "job_name": job.get("name"), "failed_step": failed_task.get("name", ""),
        "run_url": f"https://dev.azure.com/{ado.project}/_build/results?buildId={build['id']}",
        "commit_sha": build.get("sourceVersion"), "finished_at": build.get("finishTime"),
        "agent_os": "linux", "log_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
        "log_line_count": body.count("\n"),
        "issues": [mask_identity(masker.mask(i.get("message", "")[:300]), names)
                   for i in (failed_task.get("issues") or [])][:5],
        **extra,
    }
    (d / "meta.json").write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8", newline="\n")
    return d


def discover(args: argparse.Namespace, http: httpx.Client, masker: Masker) -> int:
    ado = Ado(args.project, http)
    job_re = re.compile(args.job_filter) if args.job_filter else None
    n, seen = args.start_id, set()
    for b in ado.failed_builds(args.max_builds):
        if b["definition"]["name"] in seen:  # one run per pipeline keeps the pool diverse
            continue
        try:
            records = ado.get(f"builds/{b['id']}/timeline").get("records") or []
        except httpx.HTTPError:
            continue
        jobs = [r for r in records if r.get("type") == "Job" and r.get("result") == "failed" and r.get("log")
                and not NOT_LINUX.search(r.get("name", "")) and (not job_re or job_re.search(r.get("name", "")))]
        for job in jobs:
            head = "\n".join(http.get(job["log"]["url"]).text.splitlines()[:80])
            if not LINUX_HINT.search(head + job.get("name", "")) or "D:\\a\\" in head:
                continue
            d = write_run(args.out, f"{args.prefix}-{n:04d}", ado, b, records, job, masker, args.max_log_lines, {})
            print(f"wrote {d} {b['definition']['name']} / {job.get('name')}")
            n += 1
            seen.add(b["definition"]["name"])
            break
    return 0


def selection(args: argparse.Namespace, http: httpx.Client, masker: Masker) -> int:
    rows = list(csv.DictReader(args.manifest.open(encoding="utf-8")))
    missing = 0
    for row in rows:
        if row.get("source") != "public_ado" or (args.only and row["run_id"] not in args.only):
            continue
        ado = Ado(row["ado_project"], http)
        build = ado.get(f"builds/{row['build_id']}")
        tl = f"builds/{row['build_id']}/timeline" + (f"/{row['timeline_id']}" if row.get("timeline_id") else "")
        records = ado.get(tl).get("records") or []
        job = next((r for r in records if r.get("type") == "Job" and r.get("name") == row["job_name"]
                    and r.get("result") == "failed" and r.get("log")), None)
        if job is None:
            print(f"skip {row['run_id']}: failed job '{row['job_name']}' not found (log retention?)", file=sys.stderr)
            missing += 1
            continue
        extra = {"passed_on_rerun": bool(row.get("timeline_id"))}
        print(f"wrote {write_run(args.out, row['run_id'], ado, build, records, job, masker, args.max_log_lines, extra)}")
    return 1 if missing else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="mode", required=True)
    a = sub.add_parser("discover")
    a.add_argument("project", help="org/project of a PUBLIC Azure DevOps project")
    a.add_argument("--max-builds", type=int, default=50, help="failed builds to inspect")
    a.add_argument("--out", type=Path, default=ROOT / "data" / "public_pool")
    a.add_argument("--prefix", default="POOL")
    a.add_argument("--start-id", type=int, default=1)
    a.add_argument("--job-filter", default="", help="regex a job name must match (e.g. '^linux')")
    s = sub.add_parser("selection")
    s.add_argument("manifest", type=Path)
    s.add_argument("--out", type=Path, default=ROOT / "data" / "public")
    s.add_argument("--only", nargs="*", default=[], help="rebuild only these run ids")
    for p in (a, s):
        p.add_argument("--max-log-lines", type=int, default=20000)
    args = ap.parse_args()
    masker = Masker.from_config()
    with httpx.Client(timeout=60, follow_redirects=True, headers={"User-Agent": "cicd-rca-research-script"}) as http:
        return discover(args, http, masker) if args.mode == "discover" else selection(args, http, masker)


if __name__ == "__main__":
    sys.exit(main())
