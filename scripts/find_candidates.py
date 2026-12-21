"""Targeted candidate search in PUBLIC Azure DevOps projects (step 2 of docs/DATASET.md).

The plain candidate pool (fetch_public_ado_logs.py discover) is dominated by CODE and DEPENDENCY
failures. This script finds candidates for the under-represented categories. It only reads
public build data anonymously and writes a JSON list of candidates for manual review; nothing
here becomes a label automatically.

  signatures  scan the first failed Linux task log of recent failed builds for error signatures
              (AGENT: disk, memory, lost agent, DNS; CRED: HTTP 401/403, expired tokens;
              APT: apt/dpkg errors; NET: resets, 5xx, timeouts) and save a snippet around the match.
  reruns      find builds where a Linux job FAILED on attempt 1 and PASSED on a rerun of the same
              build (same commit). These are FLAKY candidates; the timeline id of the failed
              attempt goes into the manifest so the failed log can be fetched again.

Usage:
  python scripts/find_candidates.py signatures dnceng-public/public --max-builds 400 --out cand_dn.json
  python scripts/find_candidates.py reruns dnceng-public/public --max-builds 400 --out flaky_dn.json
  python scripts/find_candidates.py reruns azure-sdk/public --result-filter failed --out flaky_az.json
"""

from __future__ import annotations

import argparse
import collections
import concurrent.futures as cf
import json
import re
from pathlib import Path
from typing import Any

import httpx

API = {"api-version": "7.0"}
SIGNATURES = {
    "AGENT": r"No space left on device|lost communication with the server|ran longer than the maximum time"
             r"|agent did not connect|Temporary failure in name resolution|Could not resolve host|Connection timed out"
             r"|Killed\s+\S|exit code '?137|out of memory|OOMKilled|##\[error\]The operation was canceled",
    "CRED": r"401 \(Unauthorized\)|\b401 Unauthorized|403 Forbidden|status code 401|AADSTS\d+|could not read Username"
            r"|authentication failed|Authentication failed|token (is )?(expired|invalid)|expired (token|credential|secret"
            r"|certificate)|ClientAuthenticationError|CredentialUnavailableError|Unauthorized",
    "APT": r"Hash Sum mismatch|Unable to locate package|E: Failed to fetch|Unable to fetch some archives"
           r"|404\s+Not Found \[IP|is not signed|NO_PUBKEY|Release file .* is not valid|apt-get .* exited"
           r"|dpkg was interrupted|Could not get lock /var/lib/dpkg",
    "NET": r"ECONNRESET|ETIMEDOUT|Connection reset by peer|503 Service Unavailable|502 Bad Gateway"
           r"|TLS handshake timeout|i/o timeout|Read timed out|RemoteDisconnected",
}
NOT_LINUX_JOB = re.compile(r"(?i)win|osx|mac|ios")
NOT_LINUX_LOG = re.compile(r"D:\\a\\|C:\\|/Users/runner|Darwin")


def list_builds(http: httpx.Client, base: str, result: str, limit: int) -> list[dict[str, Any]]:
    builds: list[dict[str, Any]] = []
    token = None
    while len(builds) < limit:
        params: dict[str, Any] = {**API, "resultFilter": result, "queryOrder": "finishTimeDescending",
                                  "$top": min(500, limit - len(builds))}
        if token:
            params["continuationToken"] = token
        r = http.get(f"{base}/builds", params=params)
        r.raise_for_status()
        builds += r.json()["value"]
        token = r.headers.get("x-ms-continuationtoken")
        if not token:
            break
    return builds


def scan_signatures(http: httpx.Client, base: str, build: dict[str, Any]) -> list[dict[str, Any]]:
    compiled = {k: re.compile(v) for k, v in SIGNATURES.items()}
    found: list[dict[str, Any]] = []
    recs = http.get(f"{base}/builds/{build['id']}/timeline", params=API).json().get("records") or []
    jobs = {r["id"]: r for r in recs if r.get("type") == "Job"}
    for rec in recs:
        if rec.get("type") != "Task" or rec.get("result") != "failed" or not rec.get("log"):
            continue
        job = jobs.get(rec.get("parentId"), {})
        if NOT_LINUX_JOB.search(job.get("name", "")):
            continue
        text = http.get(rec["log"]["url"]).text
        if NOT_LINUX_LOG.search(text[:20000]):
            continue
        for sig, pattern in compiled.items():
            m = pattern.search(text)
            if m:
                found.append({"sig": sig, "build_id": build["id"], "pipeline": build["definition"]["name"],
                              "job": job.get("name"), "task": rec["name"],
                              "match": text[max(0, m.start() - 300):m.end() + 300]})
        break  # first failed Linux task only
    return found


def scan_reruns(http: httpx.Client, base: str, build: dict[str, Any]) -> list[dict[str, Any]]:
    recs = http.get(f"{base}/builds/{build['id']}/timeline", params=API).json().get("records") or []
    for rec in recs:
        if (rec.get("type") != "Job" or (rec.get("attempt") or 1) <= 1 or rec.get("result") != "succeeded"
                or not rec.get("previousAttempts") or NOT_LINUX_JOB.search(rec.get("name", ""))):
            continue
        prev = rec["previousAttempts"][-1]
        old = http.get(f"{base}/builds/{build['id']}/timeline/{prev['timelineId']}", params=API).json()
        old_recs = old.get("records") or []
        old_job = next((x for x in old_recs if x["id"] == prev["recordId"]), None)
        if old_job and old_job.get("result") == "failed" and old_job.get("log"):
            task: dict[str, Any] = next((x for x in old_recs if x.get("parentId") == old_job["id"] and x.get("type") == "Task"
                         and x.get("result") == "failed"), {})
            return [{"build_id": build["id"], "pipeline": build["definition"]["name"], "job": rec["name"],
                     "attempt": rec["attempt"], "failed_task": task.get("name"),
                     "failed_log_url": old_job["log"]["url"], "timeline_id": prev["timelineId"],
                     "record_id": prev["recordId"], "passed_log_url": (rec.get("log") or {}).get("url"),
                     "commit": build.get("sourceVersion")}]
    return []


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["signatures", "reruns"])
    ap.add_argument("project", help="org/project of a PUBLIC Azure DevOps project")
    ap.add_argument("--max-builds", type=int, default=300)
    ap.add_argument("--result-filter", default="", help="builds to list (default: failed for signatures, "
                    "succeeded for reruns; use 'failed' to find reruns that failed again)")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    base = f"https://dev.azure.com/{args.project}/_apis/build"
    result = args.result_filter or ("failed" if args.mode == "signatures" else "succeeded")
    scan = scan_signatures if args.mode == "signatures" else scan_reruns
    with httpx.Client(timeout=60, follow_redirects=True) as http:
        builds = list_builds(http, base, result, args.max_builds)

        def safe(build: dict[str, Any]) -> list[dict[str, Any]]:
            try:
                return scan(http, base, build)
            except (httpx.HTTPError, ValueError, KeyError):
                return []

        with cf.ThreadPoolExecutor(8) as ex:
            found = [x for xs in ex.map(safe, builds) for x in xs]
    args.out.write_text(json.dumps(found, indent=1) + "\n", encoding="utf-8")
    summary = collections.Counter(x["sig"] for x in found) if args.mode == "signatures" else len(found)
    print(f"{args.project}: {len(builds)} builds scanned, candidates: {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
