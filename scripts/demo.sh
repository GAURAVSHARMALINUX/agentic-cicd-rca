#!/usr/bin/env bash
# Viva demo (about 5 minutes). Runs fully offline with the deterministic mock LLM.
# For a real model:  PROVIDER=anthropic ./scripts/demo.sh   or   PROVIDER=ollama ./scripts/demo.sh
set -euo pipefail
cd "$(dirname "$0")/.."
P="--provider ${PROVIDER:-offline-mock}"
pause() { echo; read -r -p "--- press Enter: $1 ---" _; echo; }

pause "1. Pre-processing: masking + Drain templates + error section (SYN-0005 has a leaked token)"
cicd-rca $P preprocess data/runs/SYN-0005 | head -30

pause "2. The DNS trap (SYN-0003): keyword baseline says DEPENDENCY"
cicd-rca $P diagnose data/runs/SYN-0003 --method keyword

pause "3. Same run, ReAct agent with read-only tools (watch the trace)"
cicd-rca $P diagnose data/runs/SYN-0003 --method agent --trace --teams-dry-run

pause "4. Flaky vs code (SYN-0011): agent checks test history and the commit diff"
cicd-rca $P diagnose data/runs/SYN-0011 --method all

pause "5. Evaluation: all three methods on the same 13 runs"
cicd-rca $P eval | sed -n '/# Evaluation summary/,/## Confusion matrix: keyword/p'
