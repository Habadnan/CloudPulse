---
name: review-feature
description: Review the current CloudPulse diff for bugs, security and architecture issues, test gaps, with verification. Read-only; reports findings by severity.
argument-hint: "[optional path or area]"
disable-model-invocation: true
allowed-tools: Read Grep Glob Bash(git status:*) Bash(git diff:*) Bash(git log:*) Bash(PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m unittest:*)
---

Review: $ARGUMENTS (default: whole working tree)

1. `git status` and `git diff` (plus untracked files, which `git diff` omits: read them). Limit to the requested area if given.
2. Look for: correctness bugs, auth/isolation breaks (agent vs operator, cross-agent data), secret exposure, input validation gaps, Firestore transaction rules (reads before writes, idempotency), SQLite/Firestore parity, Docker/.dockerignore allowlist drift, error handling, and missing or weak tests.
3. Run relevant unit tests; say which were not run or skipped (skipped = unverified).
4. Report findings grouped **High / Medium / Low**, each with `file:line`, the failure scenario, and a specific fix. End with a verdict and what remains unverified.
5. Do not edit files. Offer to apply fixes only after the user chooses which.
