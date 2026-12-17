---
id: RB-08
title: Compile errors after a commit
kind: runbook
category: CODE
---
`error: 'x' undeclared` or `undefined reference` right after a rename in a header usually means a
partial rename. Check the commit diff. Exception: `fatal error: <lib>/x.h: No such file` is
usually a missing -dev package (DEPENDENCY): look earlier in the log for a failed apt install.
