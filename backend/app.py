"""Local API. No network probes are run by this process."""
import json
import os
from pathlib import Path
import time
from typing import Literal
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from backend.models import Metrics, Devices
from cloudpulse.status import classify
from dashboard.storage import Store

ROOT = Path(__file__).resolve().parents[1]


def create_app(db_path=None):
    store = Store(db_path or os.environ.get('CLOUDPULSE_DB', ROOT / 'dashboard/data/cloudpulse.sqlite3'))
    app = FastAPI(title='CloudPulse Local API', version='0.1.0')
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['localhost', '127.0.0.1', 'testserver'])

    @app.middleware('http')
    async def local_requests(request: Request, call_next):
        if request.method == 'POST':
            origin = request.headers.get('origin')
            if request.headers.get('x-cloudpulse') not in ('agent', 'dashboard') or (origin and origin != str(request.base_url).rstrip('/')):
                return JSONResponse({'detail': 'Local CloudPulse client required'}, status_code=403)
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response

    @app.get('/')
    def dashboard():
        return FileResponse(ROOT / 'dashboard/index.html')

    @app.get('/api/v1/health')
    def health():
        state = store.state()
        last = state.get('last_received')
        observed = state.get('last_metric_observed')
        freshness_seconds = max(90, 2 * (state.get('interval', 30) + 20))
        now = time.time()
        return dict(status='ok',
                    agent_online=last is not None and now-last < freshness_seconds,
                    metrics_fresh=observed is not None and now-observed < freshness_seconds,
                    last_received=last, last_metric_observed=observed,
                    freshness_seconds=freshness_seconds)

    def configuration(event):
        return {key: getattr(event, key) for key in ('location', 'ping_host', 'dns_host', 'interval')}

    @app.post('/api/v1/metrics')
    def metrics(event: Metrics):
        config = configuration(event)
        monitor = json.dumps([event.location, event.ping_host, event.dns_host])
        # Null probe measurements must remain explicit for storage and the dashboard.
        sample = dict(timestamp=event.timestamp.isoformat(), ping=event.ping.model_dump(),
                      dns=event.dns.model_dump())
        sample['status'] = classify(sample['ping'], sample['dns'], event.interrupted)
        def save(db):
            store.save(monitor, sample, event.timestamp.timestamp(), connection=db)
            changes = {'last_received': time.time()}
            previous = store.state(db).get('last_metric_observed')
            if previous is None or event.timestamp.timestamp() > previous:
                changes.update(config, last_metric_observed=event.timestamp.timestamp())
            store.update_state(changes, db)
        inserted = store.ingest(str(event.event_id), save)
        return dict(accepted=True, duplicate=not inserted)

    @app.post('/api/v1/devices')
    def devices(event: Devices):
        def save(db):
            state = store.state(db)
            changes = {'last_received': time.time()}
            if state.get('last_metric_observed') is None:
                changes.update(configuration(event))
            if event.scan:
                scan = event.scan.model_dump()
                store.save_devices(scan, connection=db)
                if scan['scanned_at'] > state.get('last_scan_observed', -1):
                    changes.update(network_key=scan['network']['key'],
                                   last_scan_observed=scan['scanned_at'], discovery_error=None)
            else:
                changes['discovery_error'] = event.error
            if event.request_id:
                db.execute('UPDATE scan_requests SET completed=1 WHERE id=?', (event.request_id,))
            store.update_state(changes, db)
        inserted = store.ingest(str(event.event_id), save)
        return dict(accepted=True, duplicate=not inserted)

    @app.get('/api/v1/agent/commands')
    def commands():
        return dict(scan_request=store.pending_scan())

    @app.post('/api/v1/devices/scan', status_code=202)
    @app.post('/api/devices/scan', status_code=202, include_in_schema=False)
    def request_scan():
        return dict(request_id=store.request_scan())

    @app.get('/api/v1/devices')
    @app.get('/api/devices', include_in_schema=False)
    def device_history():
        return store.device_history()

    @app.get('/api/v1/history')
    @app.get('/api/samples', include_in_schema=False)
    def history(window: Literal['1h', '24h'] = '1h'):
        state = store.state()
        config = {k: state.get(k, default) for k, default in dict(location='home', ping_host='1.1.1.1', dns_host='example.com', interval=30).items()}
        monitor = json.dumps([config['location'], config['ping_host'], config['dns_host']])
        return {**config, **store.history(monitor, 1 if window == '1h' else 24)}

    @app.get('/api/v1/incidents')
    def incidents(window: Literal['1h', '24h'] = '1h'):
        return dict(incidents=history(window)['incidents'])

    return app
