"""Durable samples and incident lifecycles, scoped to a monitoring target."""
from contextlib import closing
from copy import copy
import json
from pathlib import Path
import sqlite3
import time
from contextlib import nullcontext


class Store:
    def __init__(self, path):
        self.path = str(path)
        self.agent_id = None
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS scoped_agent_state (agent_id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS scoped_scan_requests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, agent_id TEXT NOT NULL, completed INTEGER NOT NULL DEFAULT 0);
                CREATE INDEX IF NOT EXISTS scoped_scan_pending ON scoped_scan_requests(agent_id,completed);
                CREATE TABLE IF NOT EXISTS received_events (id TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS agent_state (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS scan_requests (id INTEGER PRIMARY KEY AUTOINCREMENT, completed INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS device_scans (
                    network TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS samples (
                    id INTEGER PRIMARY KEY, monitor TEXT NOT NULL,
                    recorded REAL NOT NULL, payload TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS sample_time ON samples(monitor, recorded);
                CREATE TABLE IF NOT EXISTS incidents (
                    id INTEGER PRIMARY KEY, monitor TEXT NOT NULL,
                    kind TEXT NOT NULL, opened REAL NOT NULL,
                    last_seen REAL NOT NULL, resolved REAL);
                CREATE UNIQUE INDEX IF NOT EXISTS active_incident
                    ON incidents(monitor, kind) WHERE resolved IS NULL;
            ''')

    def for_agent(self, agent_id):
        if not agent_id:
            raise ValueError('An agent identity is required')
        scoped = copy(self)
        scoped.agent_id = agent_id
        return scoped

    def scoped_key(self, value):
        return json.dumps([self.agent_id, value]) if self.agent_id is not None else value

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def save(self, monitor, sample, recorded, connection=None):
        monitor = self.scoped_key(monitor)
        ping, dns = sample['ping'], sample['dns']
        conditions = {
            'Ping check failed': ping['status'] in ('error', 'unreachable'),
            'DNS check failed': dns['status'] == 'error',
            'High latency': None if ping['latency_ms'] is None else ping['latency_ms'] > 100,
            'Packet loss': None if ping['packet_loss_percent'] is None else ping['packet_loss_percent'] > 0,
            'Slow DNS': None if dns['resolution_ms'] is None else dns['resolution_ms'] > 250,
        }
        with (nullcontext(connection) if connection else closing(self.connect())) as db, (nullcontext() if connection else db):
            if connection is None:
                db.execute('BEGIN IMMEDIATE')
            previous = db.execute('SELECT MAX(recorded) FROM samples WHERE monitor=?', (monitor,)).fetchone()[0]
            db.execute('INSERT INTO samples(monitor, recorded, payload) VALUES (?, ?, ?)',
                       (monitor, recorded, json.dumps(sample)))
            # Keep late samples in history, but never rewind live incident state.
            # Equal observation timestamps are first-write-wins for incident effects.
            # Interrupted observations also advance the watermark, without recovery.
            if (previous is not None and recorded <= previous) or sample['status'] == 'interrupted':
                return
            for kind, active in conditions.items():
                if active:
                    db.execute('INSERT OR IGNORE INTO incidents(monitor, kind, opened, last_seen) VALUES (?, ?, ?, ?)',
                               (monitor, kind, recorded, recorded))
                    db.execute('UPDATE incidents SET last_seen=? WHERE monitor=? AND kind=? AND resolved IS NULL',
                               (recorded, monitor, kind))
                elif active is False:
                    db.execute('UPDATE incidents SET resolved=? WHERE monitor=? AND kind=? AND resolved IS NULL',
                               (recorded, monitor, kind))

    def history(self, monitor, hours, now=None):
        monitor = self.scoped_key(monitor)
        now = time.time() if now is None else now
        since = now - hours * 3600
        with closing(self.connect()) as db:
            samples = [json.loads(row['payload']) for row in db.execute(
                'SELECT payload FROM samples WHERE monitor=? AND recorded>=? ORDER BY recorded, id', (monitor, since))]
            latest = db.execute('SELECT payload FROM samples WHERE monitor=? ORDER BY recorded DESC, id ASC LIMIT 1', (monitor,)).fetchone()
            incidents = [dict(row) for row in db.execute(
                'SELECT id, kind, opened, last_seen, resolved FROM incidents WHERE monitor=? AND (resolved IS NULL OR resolved>=?) ORDER BY resolved IS NOT NULL, opened DESC LIMIT 100', (monitor, since))]
        return dict(samples=samples, latest=json.loads(latest['payload']) if latest else None,
                    incidents=incidents, window_start=since, window_end=now)

    def save_devices(self, scan, connection=None):
        key = self.scoped_key(scan['network']['key'])
        with (nullcontext(connection) if connection else closing(self.connect())) as db, (nullcontext() if connection else db):
            if connection is None:
                db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT payload FROM device_scans WHERE network=?', (key,)).fetchone()
            if row and scan['scanned_at'] <= json.loads(row['payload'])['scanned_at']:
                return json.loads(row['payload'])
            previous = json.loads(row['payload'])['devices'] if row else []
            # Match by MAC where available so address changes do not duplicate devices.
            identity = lambda device: device['mac'] or device['ip']
            devices = {identity(d): {**d, 'evidence': 'Not detected this scan'} for d in previous}
            for device in scan['devices']:
                old = devices.get(identity(device), {})
                devices[identity(device)] = {**device,
                    'last_response': device['last_response'] or old.get('last_response')}
            scan = {**scan, 'devices': list(devices.values())}
            db.execute('INSERT OR REPLACE INTO device_scans(network, payload) VALUES (?, ?)',
                       (key, json.dumps(scan)))
        return scan

    def ingest(self, event_id, operation):
        event_id = self.scoped_key(event_id)
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT 1 FROM received_events WHERE id=?', (event_id,)).fetchone():
                return False
            operation(db)
            db.execute('INSERT INTO received_events VALUES (?)', (event_id,))
        return True

    def state(self, db=None):
        with (nullcontext(db) if db else closing(self.connect())) as connection:
            if self.agent_id is None:
                row = connection.execute('SELECT payload FROM agent_state WHERE id=1').fetchone()
            else:
                row = connection.execute('SELECT payload FROM scoped_agent_state WHERE agent_id=?', (self.agent_id,)).fetchone()
        return json.loads(row['payload']) if row else {}

    def update_state(self, changes, db):
        state = {**self.state(db), **changes}
        if self.agent_id is None:
            db.execute('INSERT OR REPLACE INTO agent_state VALUES (1, ?)', (json.dumps(state),))
        else:
            db.execute('INSERT OR REPLACE INTO scoped_agent_state VALUES (?, ?)', (self.agent_id, json.dumps(state)))

    def request_scan(self):
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            if self.agent_id is None:
                row = db.execute('SELECT id FROM scan_requests WHERE completed=0 LIMIT 1').fetchone()
                return row['id'] if row else db.execute('INSERT INTO scan_requests DEFAULT VALUES').lastrowid
            row = db.execute('SELECT id FROM scoped_scan_requests WHERE agent_id=? AND completed=0 ORDER BY id LIMIT 1',
                             (self.agent_id,)).fetchone()
            return row['id'] if row else db.execute('INSERT INTO scoped_scan_requests(agent_id) VALUES (?)', (self.agent_id,)).lastrowid

    def pending_scan(self):
        with closing(self.connect()) as db:
            if self.agent_id is None:
                row = db.execute('SELECT id FROM scan_requests WHERE completed=0 ORDER BY id LIMIT 1').fetchone()
            else:
                row = db.execute('SELECT id FROM scoped_scan_requests WHERE agent_id=? AND completed=0 ORDER BY id LIMIT 1',
                                 (self.agent_id,)).fetchone()
        return row['id'] if row else None

    def complete_scan(self, request_id, db):
        if self.agent_id is None:
            raise ValueError('Scan completion requires an agent identity')
        return db.execute('UPDATE scoped_scan_requests SET completed=1 WHERE id=? AND agent_id=?',
                          (request_id, self.agent_id)).rowcount > 0

    def device_history(self):
        state = self.state()
        with closing(self.connect()) as db:
            key = self.scoped_key(state['network_key']) if state.get('network_key') else None
            row = db.execute('SELECT payload FROM device_scans WHERE network=?', (key,)).fetchone() if key else None
            if not row and not state and self.agent_id is None:
                row = db.execute('SELECT payload FROM device_scans ORDER BY rowid DESC LIMIT 1').fetchone()
        scan = json.loads(row['payload']) if row else dict(devices=[], scanned_at=None)
        return {**scan, 'scanning': False, 'scan_pending': self.pending_scan() is not None,
                'error': state.get('discovery_error')}
