"""Persistent ordered delivery with idempotent events and retry backoff."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from urllib.error import HTTPError
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request(base, path, payload=None, token=None):
    body = json.dumps(payload, allow_nan=False).encode() if payload is not None else None
    headers = {'Content-Type': 'application/json', 'X-CloudPulse': 'agent'}
    if token is not None:
        headers['Authorization'] = 'Bearer ' + token
    req = Request(base.rstrip('/') + path, data=body, headers=headers)
    with build_opener(ProxyHandler({}), NoRedirect).open(req, timeout=10) as response:
        return json.load(response)


class Outbox:
    def __init__(self, path, agent_id=None, api_url=None):
        self.path = str(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS outbox (id INTEGER PRIMARY KEY, path TEXT, payload TEXT, error TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS outbox_owner (id INTEGER PRIMARY KEY CHECK(id=1), agent_id TEXT NOT NULL, api_url TEXT NOT NULL)')
            if agent_id is not None:
                db.execute('BEGIN IMMEDIATE')
                owner = db.execute('SELECT agent_id,api_url FROM outbox_owner WHERE id=1').fetchone()
                if owner is not None and owner != (agent_id, api_url):
                    raise ValueError('Outbox belongs to another agent or API; choose a separate outbox')
                if owner is None:
                    if db.execute('SELECT 1 FROM outbox LIMIT 1').fetchone():
                        raise ValueError('Legacy outbox contains unassigned events; preserve it and choose a new outbox')
                    db.execute('INSERT INTO outbox_owner VALUES (1,?,?)', (agent_id, api_url))

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    def put(self, path, payload):
        with closing(self.connect()) as db, db:
            db.execute('INSERT INTO outbox(path, payload) VALUES (?, ?)', (path, json.dumps(payload, allow_nan=False)))

    def deliver_one(self, base, sender=request):
        with closing(self.connect()) as db:
            row = db.execute('SELECT id, path, payload FROM outbox WHERE error IS NULL ORDER BY id LIMIT 1').fetchone()
        if not row:
            return False
        try:
            response = sender(base, row[1], json.loads(row[2]))
            if not response.get('accepted'):
                raise RuntimeError('API did not acknowledge the event')
        except HTTPError as exc:
            exc.close()
            if 400 <= exc.code < 500 and exc.code not in (401, 403, 408, 429):
                # Preserve rejected payloads for diagnosis without blocking later events.
                with closing(self.connect()) as db, db:
                    db.execute('UPDATE outbox SET error=? WHERE id=?', (f'HTTP {exc.code}', row[0]))
                print(f'Upload rejected (HTTP {exc.code}); event retained in outbox for inspection.', flush=True)
                return True
            raise
        with closing(self.connect()) as db, db:
            db.execute('DELETE FROM outbox WHERE id=?', (row[0],))
        return True


def upload_loop(outbox, base, stop, sender=request):
    delay = 1
    while not stop.is_set():
        try:
            delivered = outbox.deliver_one(base, sender)
            delay = 1
            if not delivered:
                stop.wait(1)
        except Exception as exc:
            print(f'API unavailable: {exc}. Queued locally; retry in {delay}s.', flush=True)
            stop.wait(delay)
            delay = min(delay * 2, 30)
