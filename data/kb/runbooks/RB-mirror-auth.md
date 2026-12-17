---
id: RB-05
title: 401/403 from the authenticated package mirror or registry
kind: runbook
category: CREDENTIALS
---
Symptom: `401 Unauthorized` on InRelease, or `unauthorized: authentication required` on docker push.
Cause: expired or rotated token in the variable group / service connection.
Fix: rotate the token, update the variable group or service connection, rerun. A 401 is never a
mirror outage.
