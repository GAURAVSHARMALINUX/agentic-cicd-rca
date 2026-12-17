---
id: RB-06
title: Unexpanded $(variable) in a path or task input
kind: runbook
category: CONFIG
---
If a log shows a literal `$(name)` in a path, the variable is not defined at that scope (renamed,
missing variable group link, or defined in another stage). Check azure-pipelines.yml and the
commit diff for renamed variables. YAML errors like `Unexpected value 'x'` point to a schema typo
(e.g. step vs steps) at the given line/column.
