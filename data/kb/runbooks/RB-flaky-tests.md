---
id: RB-07
title: Deciding between flaky test and real regression
kind: runbook
category: FLAKY
---
A failing test is FLAKY only if (a) the same commit passes on rerun, or (b) the test has an
intermittent history on the default branch and the commit does not touch the tested code.
Timing-based tests (sleep, TTL, timeouts) are frequent offenders. If the history is all-green and
the diff touches the code under test, it is a CODE regression.
