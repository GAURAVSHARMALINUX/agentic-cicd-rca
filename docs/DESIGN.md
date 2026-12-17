# PoC design notes (W10)

## How the PoC maps to the approved outline

| Outline item | PoC | Status |
|---|---|---|
| Log pre-processing (mask, error section, Drain) | `preprocess/` | done |
| LangGraph ReAct agent | `agent/graph.py` (reason → act → observe, step budget, forced final) | done |
| Read-only tools: logs+config, diff, mirror, agent health, KB | `tools/registry.py` (+ test history) | done, replay mode |
| RAG over incidents/runbooks | `kb/retriever.py` (BM25) | done; dense retriever planned |
| Hosted LLM + self-hosted open-weight model | `llm/anthropic_llm.py`, `llm/openai_compat.py` | code done, **not yet run on a real model** |
| RCA report posted on job + team chat | `report.py` Markdown + Teams card | dry run only |
| Baseline 1 keyword, Baseline 2 single prompt | `baselines/` | done |
| Metrics: accuracy, time, cost, feedback | `eval/` (accuracy, macro-F1, evidence hit, time, tokens, cost, McNemar) | engineer feedback not yet |

## Decisions (and why)

1. **JSON action protocol instead of native tool calling.** Same prompt and parser for hosted and
   small local models, so differences come from the model, not the integration.
2. **Evidence grounding.** The model gives line numbers; the text is always replaced by the real
   masked log line, and out-of-range lines are dropped. A model cannot quote lines that do not exist.
3. **Replay snapshots.** Tool state at failure time is recorded once; reruns of the experiment see
   the same world. This addresses the "tool state for past runs" risk.
4. **Masking everywhere.** Log, YAML, diff and every tool output are masked before any LLM call.
5. **BM25 first.** Deterministic and no model download; a dense retriever is a W11 comparison.

## Limitations to state honestly at mid-sem

* The offline mock is a hand-written policy built by the same person who wrote the scenarios, so
  its 13/13 is by construction. It shows the pipeline works, nothing more.
* 13 synthetic runs, invented `minutes_spent`. Real evaluation needs ~50 labelled public runs.
* Public runs (GitHub Actions / LogChunks) have **no recorded mirror or agent state**, so the
  agent's environment tools return "no observation recorded" on them. Expect the agent's advantage
  to shrink there; report it per data source.
* `root_cause_recall` is a crude lexical score. LLM-as-a-judge (Zheng et al., NeurIPS 2023) must be
  validated against engineer ratings before use.
* With n≈50, McNemar is exact but low power; report effect sizes and confidence intervals too.
* Labelling schema v0.1 has no `synthetic` source / `SYN-` id; suggest adding it in v0.2.

## Next steps (W11–13)

1. Run both real providers on the 13 synthetic runs (cost estimate first).
2. Collect and label public failed runs; add LogChunks for the error-extraction sub-evaluation.
3. Dense retriever vs BM25; time-based KB split.
4. Engineer feedback form on the generated reports (small user study).
