# Architecture

Source of truth for details: `README.md` (local behavior) and `docs/phase3-cloud.md` (Firestore/Cloud Run design).
This file separates **Current** (exists in code) from **Proposed** (not built).

## Current

```text
Agent (agent/run.py) ──HTTP loopback, Bearer──▶ FastAPI (backend/app.py) ─▶ Store+Registry ─▶ SQLite | Firestore
  ├ monitor.py: ping/DNS probes                          ▲                      (CLOUDPULSE_STORAGE)
  ├ discovery.py: macOS ARP/ping scan                    └ serves dashboard/index.html (operator token in memory)
  ├ transport.py: SQLite outbox, retry/backoff
  └ heartbeat worker (30 s, not queued)
```

**Agent** – separate workers for metrics, discovery, heartbeat. Outbox bound to agent ID + API URL; events have stable UUIDs.
Enrolls once via a single-use invitation (`agent/enroll.py`), stores a private credential file (mode 0600).

**Backend** (`backend/`)
- `app.py` app factory, auth deps (operator token vs agent token), POST origin/`X-CloudPulse` check, TrustedHost, security headers.
- `models.py` pydantic validation. `registry.py` enrollment/agents/credentials (SQLite; SHA-256 hashed secrets).
- `settings.py` env config; fails closed (Cloud Run requires Firestore + HTTPS origin). `serve.py` honors `PORT`.
- `firestore.py` `FirestoreStore` / `FirestoreRegistry` with transactional ingest (event marker + sample + incidents + state).
- `manage.py` operator CLI (init, invite, revoke).

**Data** – SQLite default (`dashboard/storage.py`, file `dashboard/data/*.sqlite3`, git-ignored). Firestore layout in
`docs/phase3-cloud.md` (`enrollments`, `credentials`, `agents/{id}/{state,events,commands,networks,monitors/...}`).
History capped at 5,000 samples, incidents at 100. No retention/TTL.

**Docker** – `backend/Dockerfile` (python:3.14-slim, non-root, installs `requirements-cloud.txt`, allowlist COPY +
allowlist `.dockerignore`). Local-only volumes for `/data` and `/config`. `scripts/smoke_docker.py` exercises the image offline.

**Cloud infra** – none provisioned. **CI/CD** – none (no `.github/`).

**Auth model** – one trusted operator, many agents; no tenants/user accounts. Agent identity/location come from the credential.

## Proposed (not built)
1. GitHub Actions: unit tests, `python -m compileall`, Docker build + smoke on PR; later emulator job for Firestore tests.
2. Linting/formatting (ruff) and dependency audit (pip-audit) in CI.
3. Cloud Run service (min 0 / max 1 instance, 512 MiB), Firestore, Secret Manager for operator token, runtime service
   account with `roles/datastore.user` + secret accessor only; separate deploy identity.
4. Terraform for the above; GitHub OIDC/Workload Identity Federation (no long-lived keys); budget alert.
5. HTTPS agent transport (currently loopback HTTP only), rate limiting, retention/TTL, token rotation, sharded inventory,
   Cloud Logging/Monitoring, alerting, optional Next.js dashboard (original plan).
6. Later: AI-infra layer (e.g., anomaly summaries) — undefined; needs a plan.
All proposed items need explicit approval before any cloud action.
