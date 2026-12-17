---
id: RB-01
title: 'apt "Hash Sum mismatch" from the package mirror'
kind: runbook
category: DEPENDENCY
---
Symptom: `E: Failed to fetch ... Hash Sum mismatch` during apt-get install or update.
Usual cause: the mirror is syncing; Packages index and pool files are from different snapshots.
Check: mirror sync status / last sync time; whether other agents see the same error.
Fix: wait for sync to finish, or pin to the last consistent snapshot. Not an agent problem
unless only one agent sees it (then check its proxy cache).
