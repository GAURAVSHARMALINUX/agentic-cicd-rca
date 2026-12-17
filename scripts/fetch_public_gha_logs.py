"""Download failed job logs from PUBLIC GitHub Actions runs into data/public/ (masked on write).

STATUS: first version, not yet run against GitHub. Needs a GitHub token (GITHUB_TOKEN) because
the job-log endpoint requires authentication even for public repositories.

Each job becomes data/public/PUB-GHA-NNNN/{log.txt, meta.json}. There is no snapshot.json: for
public runs the mirror/agent tools have no recorded state, so they answer "no observation
recorded" (same limitation as LogChunks). Label the runs with the rca-labels package.

Usage:
  GITHUB_TOKEN=... python scripts/fetch_public_gha_logs.py owner/repo --max-runs 10
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from rca_agent.preprocess.masking import Masker  # noqa: E402

API = "https://api.github.com"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("repo", help="owner/name of a PUBLIC repository")
    ap.add_argument("--max-runs", type=int, default=10)
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "public")
    ap.add_argument("--start-id", type=int, default=1)
    args = ap.parse_args()
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        print("set GITHUB_TOKEN (a token with public read access is enough)", file=sys.stderr)
        return 2
    h = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
         "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "cicd-rca-research-script"}
    masker = Masker.from_config()
    n = args.start_id
    with httpx.Client(headers=h, timeout=60, follow_redirects=True) as http:
        repo = http.get(f"{API}/repos/{args.repo}").json()
        if repo.get("private"):
            print("refusing: repository is private", file=sys.stderr)
            return 2
        runs = http.get(f"{API}/repos/{args.repo}/actions/runs",
                        params={"status": "failure", "per_page": args.max_runs}).json().get("workflow_runs", [])
        for run in runs:
            jobs = http.get(f"{API}/repos/{args.repo}/actions/runs/{run['id']}/jobs").json().get("jobs", [])
            for job in (j for j in jobs if j.get("conclusion") == "failure"):
                r = http.get(f"{API}/repos/{args.repo}/actions/jobs/{job['id']}/logs")
                if r.status_code != 200:
                    print(f"skip job {job['id']}: HTTP {r.status_code}")
                    continue
                rid = f"PUB-GHA-{n:04d}"
                d = args.out / rid
                d.mkdir(parents=True, exist_ok=True)
                (d / "log.txt").write_text(masker.mask(r.text), encoding="utf-8")
                failed = next((s["name"] for s in job.get("steps", []) if s.get("conclusion") == "failure"), "")
                meta = {"run_id": rid, "source": "public_gha", "project": args.repo, "job_name": job["name"],
                        "failed_step": failed, "run_url": job.get("html_url"), "commit_sha": run.get("head_sha"),
                        "agent_os": ",".join(job.get("labels", []))}
                (d / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
                print(f"wrote {d} ({len(r.text.splitlines())} lines)")
                n += 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
