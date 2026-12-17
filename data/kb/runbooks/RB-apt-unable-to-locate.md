---
id: RB-02
title: 'apt "Unable to locate package"'
kind: runbook
category: DEPENDENCY
---
Symptom: `E: Unable to locate package <name>`.
Causes, in order to check: (1) apt-get update failed earlier in the log (look for Err:/W: lines,
DNS or 401 errors: then the real cause is AGENT or CREDENTIALS); (2) package was dropped from the
current mirror snapshot; (3) typo or wrong suite/component in sources.list (CONFIG).
Check the package on the mirror snapshot from a healthy reference agent.
