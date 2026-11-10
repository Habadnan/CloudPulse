# Phase 3: durable cloud backend (local implementation, not deployed)

## Status

Phase 2 is pushed on `codex/phase2-agent-identities`. Phase 3 is an uncommitted
implementation on its own branch. The local SQLite path remains supported.
Firestore integration must pass against the emulator before cloud deployment.
There is no provisioned Cloud Run service, Firestore database, IAM binding,
Secret Manager secret, Terraform deployment, or CI/CD pipeline from this work.

## Architecture

The agent keeps its SQLite outbox and identity binding. It uploads over HTTPS
using its revocable bearer credential; HTTP is accepted only on loopback for
local development. The browser calls FastAPI, never Firestore directly.

`CLOUDPULSE_STORAGE=sqlite` (default) retains the local store and registry.
`CLOUDPULSE_STORAGE=firestore` selects a separate document adapter; no SQLite
file is opened in that mode. `K_SERVICE` (Cloud Run) makes SQLite an error.
The backend uses Application Default Credentials from its runtime service
account. Never download a service-account JSON key for a deployment.

Firestore layout:

- `enrollments/{sha256(invitation)}`: one-use expiring enrollment metadata.
- `credentials/{sha256(agent-token)}`: agent ID binding, never raw tokens.
- `agents/{uuid}`: identity, assigned location, revocation, last heartbeat.
- Agent subcollections: `state`, `events` (idempotency), `commands`, `networks`.
- `agents/{uuid}/monitors/{sha256(target)}`: latest observation and active incidents.
- Monitor subcollections: `samples` and `incidents`, individual documents.

A transaction commits the event marker, observation, incident changes and state
together. It also reads the agent's revocation record, so a concurrent revocation
conflicts and is checked again on retry. The adapter buffers writes until all
reads are complete. Enrollment consumption and creation of the agent/credential
binding are atomic. Heartbeats represent authenticated receipt time.
Late observations remain in history but cannot rewind incident state; equal
observation timestamps use first-commit-wins for live state. Interrupted
observations advance the watermark without resolving incidents.

Queries use single-field indexes. History returns at most 5,000 samples and marks
`truncated` if there are more; incidents are limited to 100. The current dashboard
does not yet display that truncation indicator. Inventory is currently one bounded
document per network; updates above an 800 KB serialized budget fail atomically
with HTTP 413. Sharded inventory and pagination are future work.

## Local validation

Install only with permission, inside the existing virtual environment:

```sh
.venv/bin/python -m pip install -r backend/requirements-cloud.txt
```

Run a local emulator (Java required), bound to loopback only:

```sh
gcloud emulators firestore start --host-port=127.0.0.1:8085 --project=demo-cloudpulse
```

In a separate terminal:

```sh
FIRESTORE_EMULATOR_HOST=127.0.0.1:8085 PYTHONDONTWRITEBYTECODE=1 \
  .venv/bin/python -B -m unittest discover -s backend/integration_tests -v
```

Tests create distinct `demo-cp-*` projects in the emulator and refuse non-loopback
emulator endpoints. Without the environment variable the integration tests skip;
a skipped test is not verification. No live cloud credentials are required.
Stop the emulator after testing. Its disposable state is not production data.
The emulator cannot prove real IAM, quotas, production contention, TLS, or deployability.

## Deployment contract (approval required; not executed)

First review the project ID, region, Firestore location/database, budget and image
digest. Build the deployment image for `linux/amd64`. Before invoking any deployment,
provisioning, or IAM command, obtain approval for that specific plan.

Required configuration:

| Variable | Value/source |
| --- | --- |
| `CLOUDPULSE_STORAGE` | `firestore` |
| `CLOUDPULSE_GCP_PROJECT` | approved project ID |
| `CLOUDPULSE_FIRESTORE_DATABASE` | selected database, default `(default)` |
| `CLOUDPULSE_PUBLIC_ORIGIN` | exact HTTPS service origin; no path |
| `CLOUDPULSE_OPERATOR_TOKEN` | random 32+ character secret from a pinned Secret Manager version |
| `PORT` | supplied by Cloud Run; entrypoint honors it |

Do not configure `CLOUDPULSE_DB`, `FIRESTORE_EMULATOR_HOST`, or service-account keys
on Cloud Run. The container ignores forwarded headers; the explicit public origin
controls browser POST checks, and an exact host allowlist rejects other hosts.
There are no persistent filesystem requirements in Firestore mode.

Runtime service account: Firestore data access (`roles/datastore.user`) restricted
to the selected database where supported, and Secret Manager accessor on the
single operator secret. No Owner, Editor, IAM administrator or deployment rights.
The deployment identity must be separate from the runtime identity. Terraform
and GitHub OIDC/WIF automation remain Phase 6 work.

The service must accept requests from remote agents at the transport layer;
CloudPulse authenticates every telemetry/data request using application bearer
credentials. Google IAM invocation authentication cannot directly substitute for
these per-agent credentials. Making the service reachable publicly requires
explicit approval. `/healthz`, static dashboard and API documentation are public;
enrollment exchange requires a one-use secret. No unauthenticated telemetry or
inventory access is allowed. Disable direct Firestore client access with deny-all
rules if Firebase/mobile/web access is configured; server SDK access uses IAM.

Before public exposure, evaluate abuse controls and read costs. Each authentication
reads a credential and agent document; dashboard polling also incurs Firestore reads.
A max-instance limit and budget alert are cost controls, not hard billing caps.
Proposed initial service sizing for review: zero minimum instances, one maximum
instance, one CPU, 512 MiB RAM, modest concurrency. Benchmark before accepting
these as final production settings.

Deploy index exemptions from `firestore.indexes.json` before large inventories.
No composite indexes are needed by the implemented queries. The emulator does
not enforce all production index limits.

## Release and rollback checks

After approval and deployment, verify anonymous requests return 401, wrong-agent
requests return 403, enrollment/revocation, heartbeat, duplicate and delayed
telemetry, agent retry through a temporary API outage, and data persistence across
revision restarts. Use synthetic telemetry before enrolling real locations.
Validate production Firestore indexes and the actual runtime IAM identity.

Record the image digest and previous healthy Cloud Run revision. A rollback routes
traffic to that revision; do not delete the database or restore SQLite as a fallback.
The current Firestore schema is additive but has no automated migrations. Keep
credential and secret version compatibility when rolling back. Actual rollback
commands and a rehearsed runbook remain unverified until deployment is authorized.

## Known limitations

Single trusted operator; no user accounts or customer tenancy. No agent credential
rotation beyond revoke/re-enroll. No retention/TTL policy yet: samples and dedup
markers accumulate. Never expire dedup markers sooner than the supported agent
retry window. Enrollment retention, pagination, rate limiting, backups, alerts and
observability need subsequent work. Local data is not migrated automatically.

## References

- [Firestore transactions](https://firebase.google.com/docs/firestore/manage-data/transactions)
- [Firestore emulator](https://docs.cloud.google.com/firestore/native/docs/emulator)
- [Cloud Run container contract](https://cloud.google.com/run/docs/container-contract)
- [Cloud Run secrets](https://docs.cloud.google.com/run/docs/configuring/services/secrets)
- [Firestore IAM](https://firebase.google.com/docs/firestore/security/iam)
