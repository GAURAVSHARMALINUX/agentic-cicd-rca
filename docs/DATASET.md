# Evaluation dataset: 100 public failed CI runs

Phase W3–4 (data collection and labelling). Status: **draft labels, needs annotator review.**
Collected: 21 December 2026 (Azure DevOps builds that finished in the weeks before that date).

`data/public/` holds 100 real failed CI runs from public sources: 91 Azure DevOps runs from open-source
projects and 9 runs from the LogChunks dataset. No company logs are used. The 13 synthetic runs in
`data/runs/` are kept separately for tests and the demo, and are not part of the 100.

## Sources

| source | URL | runs | access |
|---|---|---|---|
| conda-forge feedstocks (Azure Pipelines) | https://dev.azure.com/conda-forge/feedstock-builds/_build | 29 | public, anonymous |
| .NET Foundation / dotnet (runtime, aspnetcore, roslyn, maui, sdk, ...) | https://dev.azure.com/dnceng-public/public/_build | 35 | public, anonymous |
| Azure SDK (all language repos, TypeSpec, tools) | https://dev.azure.com/azure-sdk/public/_build | 26 | public, anonymous |
| vcpkg | https://dev.azure.com/vcpkg/public/_build | 1 | public, anonymous |
| LogChunks (Brandt et al., MSR 2020), Travis CI logs, CC BY 4.0 | https://zenodo.org/records/3632351 | 9 | public download |

Every run's own URL (`https://dev.azure.com/<org>/<project>/_build/results?buildId=<id>`), pipeline,
job name and build id are in `data/public/manifest.csv` and in each run's `meta.json`. Note that
Azure DevOps deletes old build logs after its retention period, so the links will stop working after
some weeks; the masked copies in `data/public/` are the frozen dataset.

## Licences and terms

* The Azure DevOps logs are build output that these open-source projects publish openly (anyone can
  read them without an account). The projects' code is under open licences (conda-forge feedstocks:
  BSD-3-Clause; dotnet, Azure SDK, vcpkg: MIT), but the logs themselves carry no separate licence.
  They are redistributed here only in masked form, for research, with a link back to the original
  run. A run is removed on request.
* LogChunks: Brandt, C. E., Panichella, A., Zaidman, A. and Beller, M., "LogChunks: A Data Set for
  Build Log Analysis", MSR 2020, data on Zenodo (record 3632351), licence CC BY 4.0. Logs are used
  unchanged apart from masking.

## How the runs were selected

1. **Candidate pool** (`scripts/fetch_public_ado_logs.py discover`): recent failed builds of each
   project, one failed Linux job per pipeline (about 160 candidates).
2. **Targeted search** (`scripts/find_candidates.py signatures` and `reruns`) for under-represented categories: failed Linux task logs scanned for
   signatures of disk/memory/network problems, `apt`/`dpkg` errors and HTTP 401/403; and successful
   builds whose job **failed on attempt 1 and passed on a rerun of the same commit** (evidence for
   FLAKY, recorded as `confirmation.method = rerun_passed`).
3. **Selection**: about 100 runs spread over the 6 categories, at most a few runs per failure
   pattern (for example, only one or two of the many identical CODEOWNERS-lint failures), Linux
   agents only. Run ids were shuffled (fixed seed) so the id order does not reveal the category.
4. **Rebuild** (`scripts/fetch_public_ado_logs.py selection data/public/manifest.csv`): every
   selected run is downloaded again with the final masking, so the dataset can be reproduced from
   the manifest while the logs are still retained.

## Files

| file | what |
|---|---|
| `data/public/<run_id>/log.txt` | masked job log (LF line endings) |
| `data/public/<run_id>/meta.json` | provenance: organisation/project, pipeline, build id, job, failed step, run URL, commit, log sha256 |
| `data/public/<run_id>/label.json` | draft label, schema v0.1 (`labelling/configs/label_schema.json`) |
| `data/public/manifest.csv` | one row per run: source, project, pipeline, build id, job, timeline id (reruns), run URL, draft category |
| `data/public/labels_draft.jsonl` | all 100 draft labels in one file (input for `rca-validate` and `rca-agreement`) |
| `data/public/draft_label_specs.json` | the draft label per run with the regexes that locate each evidence line |
| `scripts/fetch_public_ado_logs.py` | downloads and masks Azure DevOps runs (`discover`, `selection`) |
| `scripts/find_candidates.py` | targeted search for AGENT/CREDENTIALS/apt/network signatures and rerun-passed (FLAKY) jobs |
| `scripts/build_public_dataset.py` | rebuilds `data/public/` from the manifest, the label specs and the LogChunks archive |

## How to reproduce

```bash
pip install -e ".[dev]"   # httpx, PyYAML and the masker from src/
pip install -e labelling  # rca-validate, rca-agreement

# LogChunks: download https://zenodo.org/records/3632351/files/LogChunks.zip
# (sha256 fa2e3d10fc700cfe06b92b286741666a6389b46548356da9f0679c0d89be7fa8) and extract it, e.g. to ../LogChunks

# full rebuild: re-download the 91 Azure DevOps logs, copy the 9 LogChunks logs, write draft labels
python scripts/build_public_dataset.py --logchunks ../LogChunks
# labels only, keeping the frozen logs in data/public (works after Azure DevOps retention expires)
python scripts/build_public_dataset.py --logchunks ../LogChunks --no-fetch

rca-validate data/public/labels_draft.jsonl   # expect: 100 labels, 0 issues
```

With `--no-fetch` the rebuild gives byte-identical files to the committed ones (checked on
21 December 2026). A full rebuild only matches while Azure DevOps still retains the logs.

## Category spread (draft labels)

| category | conda-forge | dotnet | azure-sdk | vcpkg | LogChunks | total |
|---|---|---|---|---|---|---|
| CODE | 6 | 5 | 8 | 0 | 2 | 21 |
| DEPENDENCY | 15 | 2 | 5 | 0 | 3 | 25 |
| CONFIG | 6 | 3 | 4 | 0 | 2 | 15 |
| CREDENTIALS | 0 | 2 | 4 | 1 | 0 | 7 |
| AGENT | 1 | 12 | 2 | 0 | 2 | 17 |
| FLAKY | 0 | 10 | 3 | 0 | 0 | 13 |
| OTHER | 1 | 1 | 0 | 0 | 0 | 2 |
| **total** | 29 | 35 | 26 | 1 | 9 | **100** |

19 labels are confirmed by a passing rerun of the same commit; 81 rest on annotator judgement
from the log (confidence therefore capped at `medium`, as the schema requires).

Deliberate hard cases kept in the set: an earliest-cause chain where a dependency conflict makes the
solver run out of memory (exit 137 is the symptom, not the cause); an apt `403 Forbidden` that
comes from the agent's egress proxy rather than the mirror (AGENT, not CREDENTIALS); `dpkg` locked
by `unattended-upgrades` on a fresh agent; transient checkout failures that passed on rerun.

## Masking and privacy

Applied before anything is written to disk (`fetch_public_ado_logs.py`):

* `configs/masking.yaml` secret and private-host patterns (same masker the agent uses);
* e-mail addresses → `<EMAIL>`; names of the people who triggered the build → `<PERSON>`;
  personal branch prefixes `users/<alias>/` → `users/<PERSON>/`; the git fetch branch listing → `<REF>`;
* Azure DevOps timestamps removed; logs longer than 20,000 lines keep the head, the failed step's
  section and the tail (omitted parts are marked in the log).

Checks run on the final set: no secret pattern matches (`Masker.leaks`), no e-mail addresses,
label schema validator: 100 labels, 0 issues. Project and organisation names (for example
`conda-forge/boto3-feedstock`) are kept because they are public and needed for provenance.

## Label status and review

Every `label.json` is a **draft** written from the log only: `annotation.annotator_id = A90`,
`annotation.notes` says "DRAFT ... NEEDS REVIEW", `minutes_spent = 0` (placeholder) and
`meta.json` has `"label_status": "draft_needs_review"`. Before these labels are used as gold:

1. The annotator reviews each run (category, root cause, evidence lines), times their own
   diagnosis into `minutes_spent`, and sets their own `annotator_id` (e.g. `A01`).
2. A second annotator labels at least 30% of the runs independently; agreement is computed with
   `rca-agreement` (Cohen's kappa, target ≥ 0.70) and disagreements are adjudicated.
3. Only then change `label_status` to `reviewed` and use the set for the experiments.

## Known limitations

* No `snapshot.json`: mirror/agent state was not recorded at failure time for public runs, so the
  mirror and agent-health tools answer "no observation recorded". The agent can still use the log tools
  and the knowledge base.
* CREDENTIALS is small (7 runs): public projects rarely expose authentication failures. Results
  for this category must be reported with that caveat.
* Several dotnet runs come from the "Monitor Helix Jobs" step, where the failing tests ran on other
  machines; the job itself ran on a Linux agent.
* LogChunks logs are Travis CI, not Azure DevOps; they test generalisation across CI platforms.
