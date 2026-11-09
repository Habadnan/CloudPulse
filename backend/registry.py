"""Local identity registry. Only hashes of random bearer credentials are stored."""
from contextlib import closing
import hashlib
import secrets
import sqlite3
import time
from uuid import uuid4


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Registry:
    def __init__(self, path):
        self.path = str(path)
        with closing(self.connect()) as db, db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS registered_agents (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, location TEXT NOT NULL,
                    token_hash TEXT UNIQUE NOT NULL, enrolled_at REAL NOT NULL,
                    revoked INTEGER NOT NULL DEFAULT 0, last_heartbeat REAL);
                CREATE TABLE IF NOT EXISTS enrollments (
                    token_hash TEXT PRIMARY KEY, name TEXT NOT NULL, location TEXT NOT NULL,
                    expires_at REAL NOT NULL, used INTEGER NOT NULL DEFAULT 0);
            ''')

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def invitation(self, name, location, ttl=600):
        token = secrets.token_urlsafe(32)
        expires = time.time() + ttl
        with closing(self.connect()) as db, db:
            db.execute('INSERT INTO enrollments VALUES (?, ?, ?, ?, 0)',
                       (digest(token), name, location, expires))
        return {'enrollment_token': token, 'expires_at': expires}

    def enroll(self, token):
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            invitation = db.execute('SELECT * FROM enrollments WHERE token_hash=?', (digest(token),)).fetchone()
            if not invitation or invitation['used'] or invitation['expires_at'] <= time.time():
                return None
            agent_id, credential = str(uuid4()), secrets.token_urlsafe(32)
            db.execute('UPDATE enrollments SET used=1 WHERE token_hash=?', (digest(token),))
            db.execute('INSERT INTO registered_agents(id,name,location,token_hash,enrolled_at) VALUES (?,?,?,?,?)',
                       (agent_id, invitation['name'], invitation['location'], digest(credential), time.time()))
        return dict(agent_id=agent_id, token=credential, location=invitation['location'])

    def authenticate(self, token, db=None):
        if db is None:
            with closing(self.connect()) as connection:
                return self.authenticate(token, connection)
        row = db.execute('SELECT id,name,location FROM registered_agents WHERE token_hash=? AND revoked=0',
                         (digest(token),)).fetchone()
        return dict(row) if row else None

    def agents(self):
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute(
                'SELECT id,name,location,enrolled_at,revoked,last_heartbeat FROM registered_agents ORDER BY enrolled_at,id')]

    def get(self, agent_id):
        with closing(self.connect()) as db:
            row = db.execute('SELECT id,name,location,revoked,last_heartbeat FROM registered_agents WHERE id=?',
                             (agent_id,)).fetchone()
        return dict(row) if row else None

    def revoke(self, agent_id):
        with closing(self.connect()) as db, db:
            return db.execute('UPDATE registered_agents SET revoked=1 WHERE id=?', (agent_id,)).rowcount > 0

    def heartbeat(self, token):
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            agent = self.authenticate(token, db)
            if agent is None:
                return None
            # Receipt time represents a live authenticated request, not queued history.
            db.execute('UPDATE registered_agents SET last_heartbeat=? WHERE id=?', (time.time(), agent['id']))
        return agent['id']
