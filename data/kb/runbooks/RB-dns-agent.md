---
id: RB-03
title: '"Temporary failure resolving" mirror hostname'
kind: runbook
category: AGENT
---
Symptom: apt prints `Temporary failure resolving '<mirror>'` for every index.
If the mirror resolves and answers from other agents, the problem is local to this agent:
broken /etc/resolv.conf, netplan change after image update, or proxy env missing.
Fix: repair resolver config or drain the agent from the pool. Do not escalate to the mirror team.
