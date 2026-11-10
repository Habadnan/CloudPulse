---
name: implement-feature
description: Implement an approved CloudPulse plan incrementally with tests and verification. Never commits or deploys.
argument-hint: "[feature or backlog id]"
disable-model-invocation: true
---

Implement: $ARGUMENTS

1. Find the approved plan in this conversation or `docs/BACKLOG.md`. If none was approved, stop and suggest `/plan-feature`.
2. Run `git status` and note pre-existing uncommitted changes; never overwrite or revert them.
3. Implement in small steps, matching surrounding style (see `CLAUDE.md`). Add or update `unittest` tests with the change. No new dependencies, cloud calls, or deployments without approval.
4. After each step run the narrowest relevant suite (commands in `CLAUDE.md`); before finishing run all unit suites, plus `scripts/smoke_local.py` or Docker smoke if the change affects them. If a fix fails twice, stop and report instead of looping.
5. Report: files changed, tests added, exact commands and results (note any skipped tests as unverified), unresolved issues. Do **not** commit, push, or deploy. Suggest `/review-feature` next.
