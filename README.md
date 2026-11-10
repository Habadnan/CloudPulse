# CloudPulse

CloudPulse is a local network reliability monitoring application being developed
into a cloud-managed portfolio project. The implemented path is:

```text
Enrolled Python agents → authenticated FastAPI → SQLite → HTML/JavaScript dashboard
          ↑                     ↑
   durable SQLite outbox   live heartbeats
```

Agents collect ping latency, packet loss, system resolver timing, and optional
macOS LAN discovery. The API stores observations and incidents without probing
the network itself. Multiple agents and locations are isolated by server-assigned
identity. Phase 3 adds a Firestore adapter and Cloud Run runtime configuration; these are not deployed. See [Phase 3 implementation and deployment gates](docs/phase3-cloud.md). Terraform, cloud IAM, and CI/CD remain planned.
Agents and CLIs accept `https://` API URLs for any host, but plain `http://` only for loopback. An agent sends
its bearer token to the configured URL, so enroll only against a server you control. Nothing is deployed, and
this release is not a hardened public service.

## Local setup

Python 3.14 is verified. Discovery requires macOS; ping supports macOS/Linux.
The backend dependencies are pinned in `backend/requirements.txt`. For a new environment:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
```

Create an operator credential once. The command refuses to overwrite an existing
file and writes mode 0600. The entire `dashboard/data/` directory is ignored by Git.

```sh
.venv/bin/python -m backend.manage init \
  --operator-file dashboard/data/local.operator.json
```

Start the API/dashboard in one terminal. Missing operator configuration fails
startup; there is no unauthenticated fallback.

```sh
CLOUDPULSE_OPERATOR_TOKEN_FILE="$PWD/dashboard/data/local.operator.json" \
  .venv/bin/python -m dashboard.server
```

Create a short-lived invitation in another terminal:

```sh
.venv/bin/python -m backend.manage invite \
  --operator-file dashboard/data/local.operator.json \
  --api-url http://127.0.0.1:3000 --name home-mac --location home \
  --output agent/data/home.enrollment.json
```

Exchange it for an agent credential and start that agent:

```sh
.venv/bin/python -m agent.enroll \
  --api-url http://127.0.0.1:3000 \
  --enrollment-file agent/data/home.enrollment.json \
  --credentials agent/data/home.credentials.json

.venv/bin/python -m agent.run \
  --credentials agent/data/home.credentials.json \
  --outbox agent/data/home-outbox.sqlite3
```

The last command performs normal network measurements and discovery. For a
loopback-only demo, append `--ping-host 127.0.0.1 --dns-host localhost --no-devices`.
Repeat invitation/enrollment with different filenames for each additional agent;
each needs its own outbox. Location is assigned by the operator, not by telemetry.
Using `--location` or `--api-url` on the agent only checks that the value matches
its credential file. The optional `--interval` is a pause after collection, from
1 to 86400 seconds, not a strict sampling cadence.

Open [the dashboard](http://127.0.0.1:3000). Enter the `token` value from your
private operator JSON file, then select an agent/location. The token remains in
browser memory only: it is not stored in cookies, localStorage, or sessionStorage.
Disconnect/reload clears it. The operator can view every enrolled agent; this is
one operator managing several agents, not separate customer accounts or tenants.

The API launcher accepts `--port` and `--db`. The original terminal-only
`python3 agent/monitor.py` remains available without credentials or API uploads.

## Identity and authorization

- Operator, enrollment, and agent secrets are generated with 32 random bytes.
- The backend stores SHA-256 hashes of agent/enrollment secrets, not the secrets.
  The operator credential is read from a private file and compared by digest.
- Enrollment is single-use and expires after ten minutes by default. The API
  permits 30–3600 second lifetimes. Consumption and agent creation are atomic.
- Agent tokens can upload telemetry/heartbeats, read their own state, and poll or
  request their own scans. They cannot enroll/revoke agents or read another agent.
- The operator manages enrollment/revocation and reads or requests scans for an
  explicit `agent_id`. If exactly one agent exists, the query may be omitted.
- All data endpoints require a bearer credential, including the legacy aliases.
  Only static dashboard HTML, API schema/docs, `/healthz`, and the enrollment
  exchange are publicly reachable. The exchange requires its one-use secret.
- POST requests still require `X-CloudPulse: agent` or `dashboard`, and browser
  origins must match. That header is a browser-request safeguard, not authentication.
- Agent identity comes from the credential. A supplied location must match the
  assigned location. History, incidents, deduplication, inventory, and commands
  are scoped by identity, even when agents share UUIDs, IPs, or subnet names.
- Revocation disables subsequent agent requests and is rechecked inside new
  ingestion transactions. Historical data remains available to the operator.

To revoke an agent, use its ID from `GET /api/v1/agents`:

```sh
.venv/bin/python -m backend.manage revoke \
  --operator-file dashboard/data/local.operator.json \
  --api-url http://127.0.0.1:3000 --agent-id AGENT_UUID
```

A lost enrollment response may consume the invitation without delivering the
credential. Issue a new invitation and revoke the orphan identity; there is no
secret-recovery endpoint. Agent-token rotation is not implemented yet. Reenrollment
creates a new identity and must use a new outbox; pending events are not reassigned.
Operator rotation currently requires a new private credential file and API restart.

## API

| Method | Endpoint | Authorization / behavior |
| --- | --- | --- |
| GET | `/healthz` | Public liveness; no inventory or agent state |
| POST | `/api/v1/enrollments` | Operator; returns one-use invitation |
| POST | `/api/v1/enroll` | Exchanges invitation for agent credentials |
| GET | `/api/v1/agents` | Operator; metadata without secret hashes |
| POST | `/api/v1/agents/{id}/revoke` | Operator; revokes future agent access |
| POST | `/api/v1/metrics` | Agent; validated timestamped measurements |
| POST | `/api/v1/devices` | Agent; validated inventory or discovery error |
| POST | `/api/v1/heartbeat` | Agent; records live server receipt time |
| GET | `/api/v1/agent/commands` | Agent; its pending scan only |
| GET | `/api/v1/history?window=1h` | Agent's own data, or operator-selected `agent_id`; `24h` also supported |
| GET | `/api/v1/incidents?window=24h` | Same data scope as history |
| GET | `/api/v1/devices` | Scoped inventory and discovery status |
| POST | `/api/v1/devices/scan` | Scoped durable scan request |
| GET | `/api/v1/health` | Scoped heartbeat and measurement freshness |

Interactive schemas are at `/docs`. Send `Authorization: Bearer <credential>`
with protected requests; never put credentials in query strings.

## Heartbeats, offline collection, and shutdown

The agent sends a live heartbeat immediately and every 30 seconds from a separate
worker. `agent_online` requires a non-revoked agent and a heartbeat received less
than 90 seconds ago. Heartbeats are not queued: historical delivery must not imply
current liveness. `metrics_fresh` independently checks the newest metric observation
against `max(90, 2 * (interval + 20))` seconds. An online agent can have stale metrics.

Each queued telemetry event has a stable UUID. Sample/incident writes and the
agent-scoped deduplication key commit in one SQLite transaction. Retries back off
from 1 to 30 seconds. Timeouts, 401/403, 408/429, and server failures retain pending
events for retry. Other HTTP 4xx rejections are retained with an error and skipped
so later events can proceed. Credential failures do not discard the queue.

Outboxes are bound to both agent ID and API URL. Starting with a different owner
or URL fails before delivery. An existing nonempty Phase 1 outbox is refused because
its records have no assigned identity; preserve it and choose a new outbox path.
The backend preserves legacy tables/records but does not expose them under a newly
enrolled agent. Automatic legacy ownership migration is deliberately absent.

SIGINT/SIGTERM stop scheduling and wait for active workers to finish enqueueing.
Discovery or an upload can delay shutdown. The outbox need not drain before exit.
SIGKILL, power failure, and failed disk writes can lose an uncommitted observation.
Queues, enrollment records, deduplication keys, and history have no retention limit.

## Measurement and incident semantics

Ping latency above 100 ms, resolver timing above 250 ms, and packet loss produce
degraded status; failed probes produce error status. Resolver timing includes the
system resolver/cache/hosts path and is not an authoritative DNS-server benchmark.
Combined checks exceeding 20 seconds are labeled interrupted after returning;
individual subprocess deadlines provide cancellation.

Valid samples are retained, including late arrivals. Only observations strictly
newer than the latest stored timestamp for that agent/monitor can change incident
state. Equal timestamps keep the first observation's incident effect and latest
value. Interrupted samples advance the watermark without opening/resolving
incidents. Older samples do not reconstruct historical incidents, and previously
corrupt incident rows are not automatically repaired. Keep agent clocks correct.

## Network discovery

Discovery runs on startup and every two minutes after a scan. A manual request is
normally polled within five seconds; it remains pending until that agent uploads
a result/error. Metrics and discovery use separate workers.

The macOS implementation checks the directly attached private IPv4 network, using
bounded ping probes and ARP entries. It scans at most a /24; larger networks check
cached neighbors and the router. VPN interfaces are excluded. Inventory distinguishes
ping replies, cached neighbors, and devices not detected in the latest scan. Cache
entries do not establish online status. Sleeping/isolated/IPv6-only devices can be
missed. Actual LAN discovery remains unverified in this implementation session.

## Docker

Build and verify the current backend locally:

```sh
docker build --pull=false -f backend/Dockerfile -t cloudpulse-backend:dev .
python3 scripts/smoke_docker.py cloudpulse-backend:dev
```

The test creates private disposable credentials inside the container, uses a named
temporary volume, publishes no ports, disables external networking, and checks
non-root startup, exact image contents, enrollment, authorization, validation,
deduplication, and restart persistence. It removes its container/volume and retains
the image. No credential is baked into the image. Linux ARM64 is verified.

For a persistent local container, initialize a dedicated credential volume once:

```sh
docker run --rm --network none -v cloudpulse-config:/config \
  --entrypoint python cloudpulse-backend:dev -c \
  'import secrets; from cloudpulse.credentials import write_private; write_private("/config/operator.json", {"token":secrets.token_urlsafe(32)})'

docker run --rm --name cloudpulse-backend \
  -p 127.0.0.1:3000:3000 -v cloudpulse-data:/data \
  -v cloudpulse-config:/config:ro \
  -e CLOUDPULSE_OPERATOR_TOKEN_FILE=/config/operator.json \
  cloudpulse-backend:dev
```

The credential and database volumes persist across container replacement. The
initialization refuses to overwrite existing credentials. Obtain the operator
secret privately from `/config/operator.json`; do not commit or publish it. This
container example is local-only and is not a Cloud Run deployment.

## Verification

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m unittest discover -s agent/tests -v
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m unittest discover -s dashboard -v
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m unittest discover -s backend/tests -v
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B scripts/smoke_local.py
```

Tests use temporary databases and synthetic discovery; no cloud account is needed.
The local process smoke test uses real loopback ping/resolution, CLI enrollment,
heartbeats, offline queuing, and recovery after agent/API restart. Browser checks
cover operator login, agent switching, scoped incidents, and clearing data on logout.

The existing Starlette/HTTPX test-client deprecation warning remains. There is no
claim of public deployment, tenant/user-account isolation, token rotation, alert
notifications, database retention, load/soak performance, or complete LAN inventory.
Those require later implementation and verification. See `CLOUDPULSE_PROJECT.md`
for the original aspirational plan, not a list of completed capabilities.
