"""Authenticated local API. No network probes run in this process."""
import hmac
import json
import os
from pathlib import Path
import time
from typing import Literal
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.middleware.trustedhost import TrustedHostMiddleware
from backend.models import Metrics, Devices, Enrollment, EnrollmentExchange
from backend.registry import Registry, digest
from backend.settings import Settings
from cloudpulse.credentials import read_private
from cloudpulse.status import classify
from dashboard.storage import Store

ROOT = Path(__file__).resolve().parents[1]


def create_app(db_path=None, operator_token=None):
    settings = Settings.from_environment()
    if operator_token is None and settings.storage == 'firestore':
        # Secret Manager injects a pinned secret version as an environment variable.
        operator_token = os.environ.get('CLOUDPULSE_OPERATOR_TOKEN')
    if operator_token is None:
        filename = os.environ.get('CLOUDPULSE_OPERATOR_TOKEN_FILE')
        if not filename:
            raise RuntimeError('Set CLOUDPULSE_OPERATOR_TOKEN_FILE; run python -m backend.manage init first')
        operator_token = read_private(filename)['token']
    if not isinstance(operator_token, str) or len(operator_token) < 32:
        raise ValueError('Operator credential must contain at least 32 characters')
    operator_hash = digest(operator_token)
    if settings.storage == 'firestore':
        if db_path is not None:
            raise ValueError('db_path cannot be used with Firestore')
        from backend.firestore import FirestoreStore, FirestoreRegistry, create_client
        client = create_client(settings.project, settings.database)
        store, registry = FirestoreStore(client), FirestoreRegistry(client)
    else:
        store = Store(db_path or os.environ.get('CLOUDPULSE_DB', ROOT / 'dashboard/data/cloudpulse.sqlite3'))
        registry = Registry(store.path)
    app = FastAPI(title='CloudPulse API', version='0.3.0')
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)

    @app.middleware('http')
    async def local_requests(request: Request, call_next):
        if request.method == 'POST':
            origin = request.headers.get('origin')
            if request.headers.get('x-cloudpulse') not in ('agent', 'dashboard') or (origin and origin != (settings.origin or str(request.base_url).rstrip('/'))):
                return JSONResponse({'detail': 'CloudPulse client and matching origin required'}, status_code=403)
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        return response

    bearer = HTTPBearer(auto_error=False)

    def principal(credential: HTTPAuthorizationCredentials | None = Depends(bearer)):
        token = credential.credentials if credential else ''
        if not token or len(token) > 512:
            raise HTTPException(401, 'Bearer credential required', headers={'WWW-Authenticate': 'Bearer'})
        if hmac.compare_digest(operator_hash, digest(token)):
            return {'role': 'operator'}
        agent = registry.authenticate(token)
        if not agent:
            raise HTTPException(401, 'Invalid or revoked credential', headers={'WWW-Authenticate': 'Bearer'})
        return {**agent, 'role': 'agent', 'token': token}

    def operator(identity=Depends(principal)):
        if identity['role'] != 'operator':
            raise HTTPException(403, 'Operator credential required')
        return identity

    def agent(identity=Depends(principal)):
        if identity['role'] != 'agent':
            raise HTTPException(403, 'Agent credential required')
        return identity

    def selected(agent_id: str | None = None, identity=Depends(principal)):
        if identity['role'] == 'agent':
            if agent_id is not None and agent_id != identity['id']:
                raise HTTPException(403, 'Agent access is limited to its own data')
            return identity
        if agent_id is None:
            agents = registry.agents()
            if len(agents) != 1:
                raise HTTPException(400, 'Select an agent_id')
            agent_id = agents[0]['id']
        found = registry.get(agent_id)
        if found is None:
            raise HTTPException(404, 'Agent not found')
        return found

    def check_location(event, identity):
        if event.location is not None and event.location != identity['location']:
            raise HTTPException(403, 'Location is assigned by the operator during enrollment')

    def authenticated_ingest(scoped, event, identity, operation):
        def guarded(db):
            # Recheck revocation under the same write lock as the telemetry commit.
            if registry.authenticate(identity['token'], db) is None:
                raise HTTPException(401, 'Agent credential revoked')
            operation(db)
        return scoped.ingest(str(event.event_id), guarded)

    def configuration(event, identity):
        return {'location': identity['location'],
                **{key: getattr(event, key) for key in ('ping_host', 'dns_host', 'interval')}}

    @app.get('/')
    def dashboard():
        return FileResponse(ROOT / 'dashboard/index.html')

    @app.get('/healthz')
    def liveness():
        return {'status': 'ok'}

    @app.post('/api/v1/enrollments', status_code=201)
    def invite(event: Enrollment, identity=Depends(operator)):
        return registry.invitation(event.name, event.location, event.ttl_seconds)

    @app.post('/api/v1/enroll', status_code=201)
    def enroll(event: EnrollmentExchange):
        result = registry.enroll(event.enrollment_token.get_secret_value())
        if result is None:
            raise HTTPException(401, 'Invalid, expired, or consumed enrollment')
        return result

    @app.get('/api/v1/agents')
    def agents(identity=Depends(operator)):
        return {'agents': registry.agents()}

    @app.post('/api/v1/agents/{agent_id}/revoke')
    def revoke(agent_id: str, identity=Depends(operator)):
        if not registry.revoke(agent_id):
            raise HTTPException(404, 'Agent not found')
        return {'revoked': True}

    @app.post('/api/v1/heartbeat')
    def heartbeat(identity=Depends(agent)):
        if registry.heartbeat(identity['token']) is None:
            raise HTTPException(401, 'Agent credential revoked')
        return {'accepted': True}

    @app.get('/api/v1/health')
    def health(identity=Depends(selected)):
        state = store.for_agent(identity['id']).state()
        registered = registry.get(identity['id'])
        observed = state.get('last_metric_observed')
        last_heartbeat = registered['last_heartbeat']
        freshness_seconds = max(90, 2 * (state.get('interval', 30) + 20))
        now = time.time()
        return dict(status='ok', agent_id=identity['id'],
                    agent_online=not registered['revoked'] and last_heartbeat is not None and now-last_heartbeat < 90,
                    metrics_fresh=observed is not None and now-observed < freshness_seconds,
                    last_received=state.get('last_received'), last_heartbeat=last_heartbeat,
                    last_metric_observed=observed, freshness_seconds=freshness_seconds)

    @app.post('/api/v1/metrics')
    def metrics(event: Metrics, identity=Depends(agent)):
        check_location(event, identity)
        scoped = store.for_agent(identity['id'])
        config = configuration(event, identity)
        monitor = json.dumps([identity['location'], event.ping_host, event.dns_host])
        sample = dict(timestamp=event.timestamp.isoformat(), ping=event.ping.model_dump(),
                      dns=event.dns.model_dump())
        sample['status'] = classify(sample['ping'], sample['dns'], event.interrupted)
        def save(db):
            scoped.save(monitor, sample, event.timestamp.timestamp(), connection=db)
            changes = {'last_received': time.time()}
            previous = scoped.state(db).get('last_metric_observed')
            if previous is None or event.timestamp.timestamp() > previous:
                changes.update(config, last_metric_observed=event.timestamp.timestamp())
            scoped.update_state(changes, db)
        inserted = authenticated_ingest(scoped, event, identity, save)
        return dict(accepted=True, duplicate=not inserted)

    @app.post('/api/v1/devices')
    def devices(event: Devices, identity=Depends(agent)):
        check_location(event, identity)
        scoped = store.for_agent(identity['id'])
        def save(db):
            state = scoped.state(db)
            changes = {'last_received': time.time()}
            if state.get('last_metric_observed') is None:
                changes.update(configuration(event, identity))
            if event.scan:
                scan = event.scan.model_dump()
                scoped.save_devices(scan, connection=db)
                if scan['scanned_at'] > state.get('last_scan_observed', -1):
                    changes.update(network_key=scan['network']['key'],
                                   last_scan_observed=scan['scanned_at'], discovery_error=None)
            else:
                changes['discovery_error'] = event.error
            if event.request_id:
                if not scoped.complete_scan(event.request_id, db):
                    raise HTTPException(403, 'Scan request does not belong to this agent')
            scoped.update_state(changes, db)
        inserted = authenticated_ingest(scoped, event, identity, save)
        return dict(accepted=True, duplicate=not inserted)

    @app.get('/api/v1/agent/commands')
    def commands(identity=Depends(agent)):
        return dict(scan_request=store.for_agent(identity['id']).pending_scan())

    @app.post('/api/v1/devices/scan', status_code=202)
    @app.post('/api/devices/scan', status_code=202, include_in_schema=False)
    def request_scan(identity=Depends(selected)):
        if registry.get(identity['id'])['revoked']:
            raise HTTPException(409, 'Agent revoked')
        return dict(request_id=store.for_agent(identity['id']).request_scan())

    @app.get('/api/v1/devices')
    @app.get('/api/devices', include_in_schema=False)
    def device_history(identity=Depends(selected)):
        return store.for_agent(identity['id']).device_history()

    @app.get('/api/v1/history')
    @app.get('/api/samples', include_in_schema=False)
    def history(window: Literal['1h', '24h'] = '1h', identity=Depends(selected)):
        scoped = store.for_agent(identity['id'])
        state = scoped.state()
        config = {k: state.get(k, default) for k, default in dict(
            location=identity['location'], ping_host='1.1.1.1', dns_host='example.com', interval=30).items()}
        monitor = json.dumps([config['location'], config['ping_host'], config['dns_host']])
        return {'agent_id': identity['id'], **config, **scoped.history(monitor, 1 if window == '1h' else 24)}

    @app.get('/api/v1/incidents')
    def incidents(window: Literal['1h', '24h'] = '1h', identity=Depends(selected)):
        return dict(incidents=history(window, identity)['incidents'])

    return app
