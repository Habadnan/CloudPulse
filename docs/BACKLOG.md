# Backlog

Priority order. Each item is one verifiable task. Update status here via `/handoff`.

## B1 — Verify Phase 3 Firestore adapter against the emulator  [DONE 2026-11-09: 6/6 pass, 0 skipped]
Why: the adapter is the largest unverified code. Needs: approval to `pip install -r backend/requirements-cloud.txt` into `.venv`; Java + `gcloud emulators firestore`.
Acceptance:
- Emulator bound to 127.0.0.1:8085; `backend/integration_tests` run with `FIRESTORE_EMULATOR_HOST` set: 0 skipped, 0 failures (output recorded in PROJECT_STATUS).
- Any adapter bug found is fixed with a regression test; SQLite suites still pass.

## B2 — Review and commit Phase 3  [P0] (review + fixes done; awaiting user approval to commit)
Acceptance: `/review-feature` run on the working-tree diff with no unresolved high/medium findings; README/docs match behavior (incl. stale `phase2-review` tag); user explicitly approves commit; commit on this branch only; no secrets in diff.

## B3 — Docker verification of Phase 3 image  [DONE 2026-11-09 sqlite mode; Firestore-mode image test still open]
Acceptance: `docker build` and `scripts/smoke_docker.py` pass for the current Dockerfile in sqlite mode; output recorded; image contains `firestore.py`, `settings.py`, `serve.py`.

## B4 — GitHub Actions CI  [P1]
Acceptance: `.github/workflows/ci.yml` runs agent/dashboard/backend unit tests on PR + push with Python 3.14, pinned action versions, read-only `permissions`, no secrets, no deploy. Green run on a branch.

## B5 — Lint/format + dependency audit  [P2]
Acceptance: ruff config (minimal rules) with the existing code passing or a documented baseline; `pip-audit` on `backend/requirements-cloud.txt` reported; wired into CI. New dev dependencies approved first.

## B6 — Emulator job in CI  [P2]
Acceptance: CI job starts Firestore emulator and runs integration tests with 0 skipped.

## B7 — HTTPS agent transport design  [P2]
Acceptance: written plan (`/plan-feature`) for allowing non-loopback HTTPS while keeping loopback HTTP; tests for rejecting plain remote HTTP.

## B8 — Cloud Run + Terraform plan (no execution)  [P3]
Acceptance: reviewed plan listing project, region, budget, IAM roles, costs; **no** apply/deploy until explicitly approved.

## B9 — Retention/TTL, rate limiting, token rotation  [P3]
Acceptance: per-feature plan with tests; dedup markers never expire before agent retry window.

## B10 — Dashboard: show `truncated` flag; fix deprecation warning (httpx2)  [P3]
