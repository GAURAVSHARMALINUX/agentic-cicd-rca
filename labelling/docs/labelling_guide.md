# Labelling Guide v0.1 — Failure Root Cause Dataset

**Plan phase:** W3–4, Data collection and labelling.
**Status:** first draft. Items marked **[GUESS]** are proposals to confirm after the pilot round.

## 1. Data sources

| Source id | What it is | Target size | Ground truth comes from |
|---|---|---|---|
| `public_ado` | Failed runs of open-source projects on public Azure DevOps organisations | ~25 **[GUESS]** | fix commit, linked issue, or rerun on the same commit |
| `public_gha` | Failed GitHub Actions runs of open-source repos on Ubuntu runners | ~25 **[GUESS]** | same as above |
| `logchunks` | LogChunks (Brandt et al., MSR 2020): ~800 Travis CI build logs from 80 GitHub repos, each with a hand-marked chunk explaining the failure | sample of 150–200 **[GUESS]** | the dataset's chunk (evidence); our category is labelled on top |
| `internal_ado` | Company runs. Kept in the schema only for an optional later in-house check; never committed | 0 for now | engineer confirmation |

Decision (16 Dec 2026): the evaluation set uses **public pipelines** instead of company runs.

Effect on the evaluation (to state in the Threats to Validity section):
- The "~50 real failed runs with confirmed root cause" become ~50 public runs. A run is eligible only if its root cause can be confirmed from public traces (fix commit, issue, or rerun on the same commit passing).
- Public projects use public mirrors (archive.ubuntu.com, PyPI, npm), so *internal apt mirror* failures will be rarer. DEPENDENCY must be sampled on purpose (search logs for `Hash Sum mismatch`, `Unable to locate package`, `404  Not Found`).
- Build-agent and credential failures are under-represented on hosted runners. Use stratified sampling with a minimum of 5 runs per category **[GUESS]**, and report per-category results.
- The **mirror check** and **agent health** tools cannot query real public infrastructure after the fact. Record a frozen snapshot per run (e.g. mirror HTTP status recorded at collection time, or a synthetic replay) so all three methods see the same inputs.
- LogChunks is Travis CI, not Azure DevOps; it is used for generalisation, not as the main set.
- Engineer feedback (user study) still uses colleagues, but only on public runs, so no company logs leave the company.

## 2. Categories

Machine-readable definitions, include/exclude rules and subcategories are in `configs/categories.yaml`. Summary:

| Code | Label when… | Not when… |
|---|---|---|
| CODE | Deterministic compile / test / lint failure from the commit; reproduces on rerun | It passes on rerun → FLAKY |
| DEPENDENCY | A package or artefact cannot be resolved or installed; mirror down or stale for everyone | 401/403 → CREDENTIALS; only this agent cannot reach it → AGENT |
| CONFIG | Pipeline YAML, variables, task inputs, paths or pool demands are wrong | Secret exists but expired → CREDENTIALS |
| CREDENTIALS | Token, service connection, key or certificate expired, revoked or lacking permission | TLS error from wrong agent clock → AGENT |
| AGENT | Disk, memory, local network/DNS, agent lost, wrong image | Mirror down for all agents → DEPENDENCY |
| FLAKY | Same commit passes on rerun, or known-flaky history | No rerun and no history → CODE, confidence low |
| OTHER **[GUESS]** | None fits or log too short; note required | — |

## 3. Decision procedure and tie-breaks

1. Find the **first** error-level line in the failed step (not the last red line).
2. Follow the causal chain backwards: if error A makes error B happen, **label A** (rule 1, earliest cause). Example: disk full → truncated object file → linker error = AGENT, not CODE.
3. If two causes are **independent** (both would fail the run alone), use the precedence order (rule 2):
   `CREDENTIALS > AGENT > DEPENDENCY > CONFIG > CODE > FLAKY > OTHER` **[GUESS]**.
   Reason: environment failures hide code failures; an engineer fixes them first.
4. Put the other causes in `secondary_categories`. They are reported but not scored.
5. FLAKY is only allowed with `confirmation.method` = `rerun_passed` or `known_flaky_history` (the validator enforces this). LogChunks has no rerun data, so FLAKY will be very rare there.
6. Mirror-related tie-break: 401/403 → CREDENTIALS; connection refused/timeout from this agent only → AGENT; 404 / hash mismatch / missing package from the mirror → DEPENDENCY.

## 4. Fields per run

Schema: `configs/label_schema.json` (JSON Schema 2020-12). Key fields:

- `category`, `subcategory`, `secondary_categories`
- `root_cause`: one or two sentences (20–600 chars), the mechanism, not the symptom
- `evidence[]`: line ranges in the *masked* log with role `cause` / `symptom` / `context`; at least one `cause`
- `confidence`: `low` / `medium` / `high` (`high` needs external confirmation)
- `confirmation.method` + `reference`: fix commit, issue, rerun, known flaky, engineer, or annotator judgement
- `annotation.minutes_spent`: manual diagnosis time, reused as the human time-to-diagnosis reference
- `masking`: secrets must be masked before labelling; the validator also scans text for tokens, keys, private IPs and internal hostnames

## 5. Inter-annotator agreement plan

- **Annotators:** A01 (author) and A02, a second CI/CD engineer **[GUESS: who?]**.
- **Pilot:** both label the same 10 runs, discuss disagreements, update this guide (v0.2). Pilot labels are not used for the reported agreement.
- **Main round:** both label independently a stratified ≥30% subset: 20 public runs + 50 LogChunks logs **[GUESS]**. A01 labels the rest alone.
- **Metrics** (`rca-agreement a.jsonl b.jsonl`):
  - Category: Cohen's kappa (Cohen, 1960); bands per Landis and Koch (1977). Target κ ≥ 0.70 **[GUESS]**; if below 0.60, revise the guide and relabel.
  - Confidence: linear-weighted kappa (Cohen, 1968).
  - Evidence: mean Jaccard overlap of `cause` lines.
  - Root cause text: adjudicator marks each pair as same / partly / different.
- **Adjudication:** disagreements are resolved by discussion; if still open, the supervisor decides. Final labels get `round: adjudicated`.
- Report: kappa, confusion matrix of disagreements, and how many labels changed in adjudication.

## 6. References (verified to exist; check page numbers before final submission)

- Brandt, C. E., Panichella, A., Zaidman, A., and Beller, M. (2020). LogChunks: A Data Set for Build Log Analysis. *Proc. 17th Int. Conf. on Mining Software Repositories (MSR)*, Data Showcase. https://doi.org/10.1145/3379597.3387485
- Cohen, J. (1960). A coefficient of agreement for nominal scales. *Educational and Psychological Measurement*, 20(1), 37–46.
- Cohen, J. (1968). Weighted kappa: Nominal scale agreement with provision for scaled disagreement or partial credit. *Psychological Bulletin*, 70(4), 213–220.
- Landis, J. R., and Koch, G. G. (1977). The measurement of observer agreement for categorical data. *Biometrics*, 33(1), 159–174.

## 7. Open questions

1. Is OTHER allowed, or must every run fit one of the six?
2. Who is the second annotator, and can they spend about 3–4 hours?
3. Which public Azure DevOps organisations to mine? Candidate idea: large OSS projects that publish builds on dev.azure.com; to be checked for log retention.
4. Is the precedence order right from your experience, especially AGENT vs DEPENDENCY?
