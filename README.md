# CloudPulse

A local network reliability monitoring application and cloud infrastructure portfolio project in progress. The local implementation now separates collection from the API:

```text
Local Python agent → FastAPI → SQLite → Web dashboard
                    ↑
             durable upload queue
```

The backend never pings or scans your network. A standalone agent on your Mac collects telemetry and discovered devices, queues them on disk, and uploads them over HTTP. FastAPI validates requests, records incidents, and serves the dashboard and read endpoints. Firestore, Cloud Run, agent authentication, and cloud automation remain planned; the existing HTML/CSS/JavaScript dashboard is retained; see [the project plan](CLOUDPULSE_PROJECT.md).

## Run locally

The pinned environment and Docker image are verified with Python 3.14; other Python versions have not been verified. Device discovery requires macOS; ping metrics support macOS and Linux. Install backend dependencies once from the repository root:

```sh
cd ~/Desktop/Projects/CloudPulse
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
```

In one terminal, start the API and dashboard:

```sh
cd ~/Desktop/Projects/CloudPulse
.venv/bin/python -m dashboard.server
```

In a second terminal, start the agent:

```sh
cd ~/Desktop/Projects/CloudPulse
.venv/bin/python -m agent.run
```

Open [the dashboard](http://localhost:3000) or [interactive API documentation](http://localhost:3000/docs). Ctrl+C stops each process independently. The agent also handles SIGTERM: it stops scheduling work and waits for active workers to finish before releasing its outbox lock. A scan or upload in progress can delay exit; there is no forced shutdown timer. Already queued events need not upload before exit. SIGKILL, power failure, or a failed disk write can still lose an observation that has not committed to the outbox. The dashboard remains available when the agent stops, with stale measurements labeled. The agent continues collecting when the API stops and uploads queued events when it returns.

The API launcher accepts `--port 3000` and `--db /path/to/history.sqlite3`. The agent accepts `--api-url http://127.0.0.1:3000 --location home --ping-host 1.1.1.1 --dns-host example.com --interval 30`, `--outbox /path/to/outbox.sqlite3`, and `--no-devices`. Run only one agent per local backend. Agent configuration selects the dashboard's active location and targets. The interval is a pause after each metric sample, not a strict sampling cadence.

The original terminal-only command still works without installed packages:

```sh
python3 agent/monitor.py --location home --interval 30
```

It prints JSON only; use `agent.run` to upload to the dashboard.

## API

| Method | Endpoint | Purpose |
| --- | --- | --- |
| POST | `/api/v1/metrics` | Validated timestamped ping/DNS measurements |
| POST | `/api/v1/devices` | Device discovery results or discovery errors |
| GET | `/api/v1/history?window=1h` | Metrics in the last hour (`24h` also supported) |
| GET | `/api/v1/incidents?window=24h` | Active and recently resolved incidents |
| GET | `/api/v1/devices` | Saved device inventory and discovery state |
| POST | `/api/v1/devices/scan` | Queue a scan for the local agent |
| GET | `/api/v1/agent/commands` | Agent polls for queued scans |
| GET | `/api/v1/health` | API health and recent upload status |

POST requests require `X-CloudPulse: agent` or `X-CloudPulse: dashboard`. This is a local browser-request safeguard, **not authentication**. This version supports a single trusted local agent, binds the launcher to loopback, and restricts allowed hostnames. Do not expose it publicly; authentication, HTTPS, and per-agent authorization must precede cloud deployment. The schema is generated from nested [FastAPI request models](https://fastapi.tiangolo.com/tutorial/body-nested-models/).

## Persistence and retries

Existing history stays in `dashboard/data/cloudpulse.sqlite3`; the schema is extended without deleting samples or incidents. Device inventories remain there too. The agent uses its own `agent/data/outbox.sqlite3`, without accessing the backend's database. Both data directories are ignored by Git and Docker builds.

Each queued event has a stable UUID. Accepted events and deduplication IDs commit in one database transaction, so a retry after a lost response cannot duplicate samples or incidents. Retries back off from 1 to 30 seconds. Unsent events survive agent restarts. Invalid permanent HTTP 4xx responses are retained with an error in the outbox and logged; later events can proceed. Timeouts, HTTP 408/429, and server failures are retried. Historical samples use the agent's observation time rather than upload time. Keep the Mac's clock correct. Queues and history currently have no automatic retention limit; monitor disk use for long unattended runs.

Manual scan requests persist until the agent uploads a result or discovery error. While the agent is stopped, the dashboard shows the request as queued. Device discovery and metrics use separate workers so discovery does not delay ping collection.

## Health semantics

`GET /api/v1/health` reports `agent_online` from the last accepted upload and
`metrics_fresh` from the newest metric observation time. Both use a grace period
of `max(90, 2 * (interval + 20))` seconds, returned as `freshness_seconds`.
Recent delivery of old queued telemetry proves contact, not fresh collection.
Device uploads do not replace metric-selected configuration. After upgrading an
existing database, `metrics_fresh` remains false until a metric is ingested;
there is no new heartbeat protocol in this phase. Late device scans cannot
replace newer inventory, but may still acknowledge their pending scan request.

## Network devices

The agent discovers its directly attached private IPv4 network on startup and every two minutes after each scan. **Scan network** queues an earlier scan, normally picked up within five seconds while the agent and API are connected. Discovery uses bounded ping probes and the local ARP cache.

Rows show hostname when available, IP, MAC, evidence, last detection, and last confirmed reply. A cached neighbor is not necessarily online. Missing devices remain **Not detected this scan**; that does not prove they are offline. Randomized MAC addresses can create multiple entries for one device.

Discovery supports macOS Ethernet/Wi-Fi. It scans up to a /24; larger networks check cached neighbors and the router. VPN default interfaces are excluded. Sleeping, isolated, or IPv6-only devices may be absent. Router integration would provide a more complete inventory. Device history is grouped by subnet and router MAC when available.

## History and incidents

Choose Last hour or Last 24 hours and export the selected history as JSON. Ping latency above 100 ms, DNS resolution above 250 ms, and packet loss produce degraded status. Failed probes produce error status. Checks whose combined elapsed time exceeds 20 seconds are marked interrupted after returning and excluded from the chart. Individual subprocess deadlines bound ping and resolver checks; the 20-second label is not a separate cancellation timer. These demonstration thresholds do not constitute a full network diagnosis.

Repeated problems update one active incident. Every valid sample is stored, but only samples strictly newer than the latest stored timestamp for that monitor can change incident state. Equal timestamps keep the first sample’s incident effect and latest-display value; older arrivals do not reconstruct historical incidents. Interrupted samples advance this watermark without opening or resolving incidents. This conservative policy prevents late recovery from preceding incident creation. Existing incident rows are not repaired automatically. A valid recovery check resolves it; interrupted or missing measurements cannot establish recovery. Recovery timestamps mean the moment recovery was observed. The incident view includes active incidents and up to 100 recent incidents resolved in the selected window.

## Docker backend

The agent stays on the Mac so it can see your LAN; only the API/dashboard goes in Docker:

```sh
docker build -f backend/Dockerfile -t cloudpulse-backend:local .
docker run --rm --name cloudpulse-backend -p 127.0.0.1:3000:3000 -v cloudpulse-data:/data cloudpulse-backend:local
```

Stop the locally running API before using its port for Docker. The named volume keeps container history across restarts, but starts separately from the existing local database. The same agent command uploads to either backend. The container runs as a non-root user.

## Tests

```sh
.venv/bin/python -m unittest discover -s agent/tests -v
.venv/bin/python -m unittest discover -s dashboard -v
.venv/bin/python -m unittest discover -s backend/tests -v
```

Tests cover parsers, deadlines, incident lifecycle, persistence, validation, device history, scan commands, and offline/ambiguous upload recovery without duplicate records.

## Phase 1 verification and limitations

The existing 18-test baseline passed before stabilization. Regression tests now
cover late/equal timestamps, freshness, invalid telemetry, concurrent retries,
transaction rollback, and graceful SIGINT/SIGTERM shutdown using synthetic probes.
Tests use temporary databases; they do not scan the LAN or need cloud resources.

For a real loopback telemetry and offline/restart recovery smoke test (no LAN
scan, using temporary databases and an ephemeral local port):

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B scripts/smoke_local.py
```

For an isolated Docker smoke test after building the current source:

```sh
docker build -f backend/Dockerfile -t cloudpulse-backend:phase1-review .
python3 scripts/smoke_docker.py cloudpulse-backend:phase1-review
```

The script creates uniquely named disposable Docker resources, publishes no
ports, disables external networking, verifies non-root startup, API validation,
duplicate ingestion and persistence across restart, then removes its container
and volume. It retains the built image. This is local verification, not deployment.

Known limits: actual LAN discovery remains unverified; no authentication,
multiple-agent support, retention policy, cloud persistence, Terraform or CI/CD
exists yet. The backend remains trusted-local-only. The test client currently
emits a Starlette/HTTPX deprecation warning; changing that dependency is deferred.
The project plan describes future scope, not completed deployment evidence.
