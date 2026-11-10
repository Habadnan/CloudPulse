# Decision Log

Format: ID · date · status · decision · why · alternatives · trade-offs. Append new entries; don't rewrite history.
Dates for D1–D6 are not recorded in git beyond commit order; marked "pre-2026-11" (reconstructed from README/docs, [A]).

**D1 · pre-2026-11 · accepted — Agent/API split; API never probes the network.** Why: agents sit on remote LANs. Alt: server-side probing. Trade-off: needs enrollment/auth.

**D2 · pre-2026-11 · accepted — Durable SQLite outbox on the agent with stable event UUIDs.** Why: offline tolerance, idempotent retry. Alt: in-memory queue. Trade-off: unbounded queue, no retention.

**D3 · pre-2026-11 · accepted — Server-assigned identity via single-use enrollment; hashed secrets; operator token separate.** Why: location/identity can't be spoofed by telemetry. Alt: shared API key. Trade-off: no rotation yet.

**D4 · pre-2026-11 · accepted — Heartbeats are live, not queued.** Why: queued history must not imply current liveness.

**D5 · pre-2026-11 · accepted — Loopback-only HTTP until a deployment design exists.** Trade-off: no remote agents yet.

**D6 · 2026-11 (Phase 3) · proposed/uncommitted — Firestore behind the same Store/Registry interface, selected by `CLOUDPULSE_STORAGE`; SQLite stays default.** Why: serverless, free tier, fits portfolio goal and per-agent document model. Alt: Cloud SQL (costly, always-on), Postgres on VM. Trade-offs: no ad-hoc queries/joins, 1 MiB doc limit (inventory 800 KB budget), transaction read-before-write rules, emulator ≠ production.

**D7 · 2026-11 (Phase 3) · proposed — Cloud Run uses ADC with runtime service account; no JSON keys; operator token from Secret Manager; app-level bearer auth rather than IAM invoker auth.** Why: remote agents can't present Google IAM tokens. Trade-off: service must be publicly reachable → needs rate limiting/abuse controls.

**D8 · 2026-11-09 · accepted — AI workflow: Claude Code = coding agent (Sonnet default, Opus for hard problems); ChatGPT = planning/learning/second review. State lives in repo docs (CLAUDE.md, docs/HANDOFF.md), not chat history.** Why: portability across models, lower token use. Alt: long-running sessions. Trade-off: docs must be kept current (`/handoff`).

**D9 · 2026-11-09 · accepted — Hook policy: one cheap `py_compile` check after Python edits; no tests/Docker in hooks.** Why: fast feedback without token/time cost. Alt: run unit tests on every edit (slow, noisy).
