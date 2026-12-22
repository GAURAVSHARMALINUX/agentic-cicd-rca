# Viva demo for Windows PowerShell (same 5 steps as scripts/demo.sh).
# Runs fully offline with the deterministic mock LLM by default.
# For a real model:  $env:PROVIDER = "ollama"; .\scripts\demo.ps1
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
$Provider = if ($env:PROVIDER) { $env:PROVIDER } else { "offline-mock" }

function Pause-Step([string]$Text) {
    Write-Host ""
    Read-Host "--- press Enter: $Text ---" | Out-Null
    Write-Host ""
}

Pause-Step "1. Pre-processing: masking + Drain templates + error section (SYN-0005 has a leaked token)"
cicd-rca --provider $Provider preprocess data/runs/SYN-0005 | Select-Object -First 30

Pause-Step "2. The DNS trap (SYN-0003): keyword baseline says DEPENDENCY"
cicd-rca --provider $Provider diagnose data/runs/SYN-0003 --method keyword

Pause-Step "3. Same run, ReAct agent with read-only tools (watch the trace)"
cicd-rca --provider $Provider diagnose data/runs/SYN-0003 --method agent --trace --teams-dry-run

Pause-Step "4. Flaky vs code (SYN-0011): agent checks test history and the commit diff"
cicd-rca --provider $Provider diagnose data/runs/SYN-0011 --method all

Pause-Step "5. Evaluation: all three methods on the same 13 runs"
$out = cicd-rca --provider $Provider eval
$show = $false
foreach ($line in $out) {
    if ($line -match "^# Evaluation summary") { $show = $true }
    if ($show) { $line }
    if ($show -and $line -match "^## Confusion matrix: keyword") { break }
}
