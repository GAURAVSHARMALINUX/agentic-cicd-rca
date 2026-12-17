---
id: RB-04
title: '"No space left on device" on build agents'
kind: runbook
category: AGENT
---
Typical during docker build/layer extraction or large artifact staging.
Check agent disk free and dangling docker images. Fix: `docker system prune` via the agent
maintenance job, clean _work folders, or enlarge the disk. Rerun after cleanup.
