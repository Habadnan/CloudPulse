# CloudPulse — AI instructions

Resume project showing cloud infra, DevOps, backend and (later) AI-infra skills. Network
monitoring: enrolled Python agents → authenticated FastAPI → SQLite or Firestore → HTML dashboard.
Target: Cloud Run + Firestore + Terraform + CI/CD. **Nothing is deployed.** Never describe
planned work as done; `CLOUDPULSE_PROJECT.md` is aspirational, not status.

## Read first (only what the task needs)
1. `docs/HANDOFF.md` (current state) → 2. `docs/PROJECT_STATUS.md` → 3. `docs/BACKLOG.md`
4. `docs/ARCHITECTURE.md` / `docs/DECISIONS.md` / `docs/phase3-cloud.md` only for design work.
Then read just the source files you will touch. Don't re-scan the repo.

## Stack
Python 3.14 (venv `.venv`), FastAPI/uvicorn/pydantic, stdlib `unittest`, SQLite (`dashboard/storage.py`),
optional `google-cloud-firestore`, vanilla HTML/JS dashboard, Docker (`backend/Dockerfile`).
No linter/formatter/CI configured yet (see BACKLOG).

## Layout
`agent/` collector, outbox, enroll · `backend/` API (`app.py`, `models.py`, `registry.py`,
`settings.py`, `firestore.py`, `serve.py`, `manage.py`) · `cloudpulse/` shared code ·
`dashboard/` SQLite store + local server + `index.html` · `scripts/` smoke tests · `docs/`

## Commands (run from repo root; always `-B` and `PYTHONDONTWRITEBYTECODE=1`)
```sh
.venv/bin/python -B -m unittest discover -s agent/tests
.venv/bin/python -B -m unittest discover -s dashboard
.venv/bin/python -B -m unittest discover -s backend/tests
FIRESTORE_EMULATOR_HOST=127.0.0.1:8085 .venv/bin/python -B -m unittest discover -s backend/integration_tests  # needs emulator; skipped otherwise
.venv/bin/python -B scripts/smoke_local.py
docker build --pull=false -f backend/Dockerfile -t cloudpulse-backend:dev . && python3 scripts/smoke_docker.py cloudpulse-backend:dev
```
Run the narrowest relevant suite while iterating; full suite + smoke before reporting done.
A skipped test is not verification. Never claim "verified" without command output.

## Conventions
Match surrounding style (4-space, single quotes, short docstrings, fail-closed validation).
Stdlib-first; add a dependency only with approval and pin it exactly. Don't change Docker COPY lists
without updating `.dockerignore` (allowlist). Keep SQLite path working when touching Firestore.

## Security
Never read, print, or commit `.env*`, `*.credentials.json`, `*.operator.json`, `*.enrollment.json`,
service-account keys, tokens. No service-account JSON keys for deployments (use ADC). No unauthenticated
data endpoints. Only loopback HTTP is accepted until HTTPS deployment is designed. Don't weaken auth,
origin, or host checks to make a test pass.

## Git
Branch: `codex/phase3-cloud-persistence` (uncommitted Phase 3 work exists). Never commit, push, stash, reset,
checkout over, or delete work unless the user explicitly asks in that message. Never force-push.
No deploys, cloud provisioning, IAM changes, or paid services without explicit approval of that specific plan.

## Workflow & models
Skills: `/plan-feature` → approve → `/implement-feature` → `/review-feature` → `/handoff`.
Default Sonnet for implementation. Use Opus only for hard design/debugging (Firestore transactions,
IAM/Terraform design, concurrency bugs). Stop after two failed fix attempts: record the error in
HANDOFF and re-plan instead of looping. Conceptual/learning questions → ChatGPT, not this session.
Update `docs/HANDOFF.md` + `docs/PROJECT_STATUS.md` at each milestone (`/handoff`).
