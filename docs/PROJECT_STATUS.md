# Project Status

Last updated: 2026-11-09 · Branch `codex/phase3-cloud-persistence` (Phase 3 committed in `446e085`; not pushed)
Legend: **[V]** verified by command output this session · **[A]** assumption / from docs or code reading only.

## Phase
Phase 3 (cloud persistence) — implemented locally, **uncommitted**, not deployed. Phases 1–2 are committed.
Roadmap: Phase 4 (CI) → Phase 5 (Docker/Cloud Run deploy, approval needed) → Phase 6 (Terraform + OIDC) → AI-infra.
(Phase numbering for 4–6 is inferred from `docs/phase3-cloud.md`, which names Terraform/WIF as "Phase 6". [A])

## Completed (committed)
- Local agent: ping/DNS/discovery collection, SQLite outbox, heartbeats, shutdown handling. [A: code; V: unit tests below]
- Backend API with agent enrollment, bearer auth, per-agent data isolation, revocation. [V: 30 backend tests pass]
- Dashboard (static HTML) served by local server; `dashboard/` store tests pass. [V: 7 tests]

## Partially implemented (Phase 3, committed, not deployed)
- Firestore adapter `backend/firestore.py`, `backend/settings.py` (fail-closed config), `backend/serve.py` (PORT entrypoint),
  `backend/requirements-cloud.txt`, `firestore.indexes.json`, Dockerfile/.dockerignore updates, `docs/phase3-cloud.md`.
- Settings validation tests pass. [V: `test_cloud_settings.py` is within the 30 backend tests]
- Firestore adapter: **[V] passes 6 emulator integration tests**. Real Firestore/IAM/indexes still unverified.

## Verified this session (2026-11-09)
| Command | Result |
|---|---|
| `unittest discover -s agent/tests` | 14 tests OK |
| `unittest discover -s dashboard` | 7 tests OK |
| `unittest discover -s backend/tests` | 30 tests OK (Starlette/httpx deprecation warning) |
| `unittest discover -s backend/integration_tests` (no emulator) | 6 skipped — not verification |
| Same, with Firestore emulator on 127.0.0.1:8085 | **6 OK, 0 skipped** (enrollment, isolation, dedup, late/equal/interrupted, revocation, rollback) |
| `scripts/smoke_local.py` | PASS (enrollment, heartbeat, restart recovery, SIGTERM, revocation CLI) |
| `docker build -f backend/Dockerfile -t cloudpulse-backend:dev .` + `scripts/smoke_docker.py` | PASS (non-root, image contents, auth, dedup, restart persistence) — **sqlite mode only** |
| unit suites re-run after installing `google-cloud-firestore` 2.34.1 | 14 / 7 / 30 OK |

## Not verified
- Real (non-emulator) Firestore, production index limits, contention, IAM.
- Firestore mode inside the Docker image (smoke test covers sqlite only).
- macOS LAN discovery on real hardware (README says unverified).
- Anything on Cloud Run / real Firestore / IAM / TLS.

## Known issues / gaps
- Starlette `TestClient` + httpx deprecation warning (suggests `httpx2`).
- No retention/TTL, pagination, rate limiting, token rotation, backups, alerts, observability.
- Dashboard doesn't show Firestore history `truncated` flag; inventory >800 KB fails with 413.
- Loopback-only HTTP: agents cannot yet reach a remote service.
- No CI, no linter/formatter, no dependency/security scanning, no Terraform. `README` Docker section still names image tag `phase2-review`.

## Review findings (2026-11-09)
No High. M1 (README/HTTPS drift; `local_api_url`→`validate_api_url`), M2 (transitive deps now pinned in `requirements-cloud.txt`), L1 (image tag now `dev`), L2, L3 **fixed and re-verified** (unit 14/7/30, emulator 6/6, smoke_local, Docker build+smoke all pass). Open: L4 index exemptions untested on real Firestore; Firestore mode inside the image untested.

## Blockers
None. (Env now has Java 24, gcloud 585 + cloud-firestore-emulator component, `google-cloud-firestore` 2.34.1 in `.venv`.)

## Next priorities
See `docs/BACKLOG.md`: B1 done → B2 review & commit Phase 3 → B3 CI.
