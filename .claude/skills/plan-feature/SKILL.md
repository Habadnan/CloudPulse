---
name: plan-feature
description: Plan a CloudPulse feature or backlog item before implementation. Produces a plan and waits for approval; never edits code.
argument-hint: "[feature or backlog id, e.g. B4]"
disable-model-invocation: true
---

Plan: $ARGUMENTS

1. Read `docs/HANDOFF.md`, `docs/BACKLOG.md` (the matching item) and, only if relevant, `docs/ARCHITECTURE.md` / `docs/DECISIONS.md`.
2. Inspect only the existing code the feature touches (grep first; don't load the whole repo). Check `git status` so you know what is uncommitted.
3. Output a plan with these sections: **Goal**, **Current behavior** (cite `file:line`), **Proposed steps** (small, each verifiable), **Affected files/dependencies** (flag any new dependency, Docker COPY/.dockerignore impact, and cloud/paid-service impact), **Acceptance criteria** (testable, with the exact commands), **Risks**, **Alternatives** (with a recommendation).
4. Do not modify code or docs. Stop and ask the user to approve (or amend) the plan. Suggest Opus only if the plan involves hard concurrency, IAM, or transaction design.
