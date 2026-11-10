"""Firestore adapter. No filesystem persistence or live-cloud fallback in tests.

Document IDs are hashes of external keys. Writes are buffered so every SDK read
precedes writes; retry callbacks contain no external side effects. Each agent's
state serializes ingestion, while independent agents do not share a write lock.
"""
from copy import copy, deepcopy
import json
import secrets
import time
from uuid import UUID, uuid4
from fastapi import HTTPException
from backend.registry import digest


def create_client(project, database):
    from google.cloud import firestore
    return firestore.Client(project=project, database=database)


class UnitOfWork:
    def __init__(self, transaction):
        self.transaction = transaction
        self.cache = {}
        self.writes = {}

    def get(self, ref):
        if ref.path not in self.cache:
            snapshot = ref.get(transaction=self.transaction)
            self.cache[ref.path] = snapshot.to_dict() if snapshot.exists else None
        return deepcopy(self.cache[ref.path])

    def put(self, ref, value):
        # Leave headroom under Firestore's 1 MiB document limit. In particular,
        # inventory accumulation must fail atomically instead of corrupting state.
        if len(json.dumps(value).encode()) > 800_000:
            raise HTTPException(413, 'Stored document exceeds the size budget (e.g. device inventory)')
        self.cache[ref.path] = deepcopy(value)
        self.writes[ref.path] = (ref, deepcopy(value))

    def flush(self):
        for ref, value in self.writes.values():
            self.transaction.set(ref, value)


def atomic(client, callback):
    from google.cloud import firestore

    @firestore.transactional
    def execute(transaction):
        unit = UnitOfWork(transaction)
        result = callback(unit)
        unit.flush()
        return result

    return execute(client.transaction(max_attempts=5))


def read(ref, unit=None):
    if unit is not None:
        return unit.get(ref)
    snapshot = ref.get()
    return snapshot.to_dict() if snapshot.exists else None


class FirestoreRegistry:
    def __init__(self, client):
        self.client = client
        self.collection = client.collection('agents')

    def invitation(self, name, location, ttl=600):
        token = secrets.token_urlsafe(32)
        expires = time.time() + ttl
        self.client.collection('enrollments').document(digest(token)).create(
            dict(name=name, location=location, expires_at=expires, used=False))
        return dict(enrollment_token=token, expires_at=expires)

    def enroll(self, token):
        ref = self.client.collection('enrollments').document(digest(token))
        agent_id, credential = str(uuid4()), secrets.token_urlsafe(32)

        def exchange(unit):
            invitation = unit.get(ref)
            if not invitation or invitation['used'] or invitation['expires_at'] <= time.time():
                return None
            unit.put(ref, {**invitation, 'used': True})
            unit.put(self.collection.document(agent_id), dict(id=agent_id, name=invitation['name'],
                location=invitation['location'], enrolled_at=time.time(), revoked=False, last_heartbeat=None))
            unit.put(self.client.collection('credentials').document(digest(credential)), {'agent_id': agent_id})
            return dict(agent_id=agent_id, token=credential, location=invitation['location'])

        return atomic(self.client, exchange)

    def authenticate(self, token, db=None):
        binding = read(self.client.collection('credentials').document(digest(token)), db)
        agent = read(self.collection.document(binding['agent_id']), db) if binding else None
        return agent if agent and not agent['revoked'] else None

    def agents(self):
        return sorted((doc.to_dict() for doc in self.collection.stream()), key=lambda a: (a['enrolled_at'], a['id']))

    def get(self, agent_id):
        # The API accepts query strings, not arbitrary Firestore document paths.
        try:
            if str(UUID(agent_id)) != agent_id:
                return None
        except (ValueError, TypeError, AttributeError):
            return None
        return read(self.collection.document(agent_id))

    def revoke(self, agent_id):
        if self.get(agent_id) is None:
            return False
        ref = self.collection.document(agent_id)
        def update(unit):
            value = unit.get(ref)
            if value is None:
                return False
            unit.put(ref, {**value, 'revoked': True})
            return True
        return atomic(self.client, update)

    def heartbeat(self, token):
        def update(unit):
            agent = self.authenticate(token, unit)
            if agent is None:
                return None
            unit.put(self.collection.document(agent['id']), {**agent, 'last_heartbeat': time.time()})
            return agent['id']
        return atomic(self.client, update)


class FirestoreStore:
    def __init__(self, client):
        self.client = client
        self.agent_id = None

    def for_agent(self, agent_id):
        if not agent_id:
            raise ValueError('An agent identity is required')
        scoped = copy(self)
        scoped.agent_id = agent_id
        return scoped

    @property
    def root(self):
        if self.agent_id is None:
            raise ValueError('Firestore data access requires an agent identity')
        return self.client.collection('agents').document(self.agent_id)

    def state(self, db=None):
        return read(self.root.collection('state').document('current'), db) or {}

    def update_state(self, changes, db):
        db.put(self.root.collection('state').document('current'), {**self.state(db), **changes})

    def ingest(self, event_id, operation):
        ref = self.root.collection('events').document(digest(event_id))
        def insert(unit):
            if unit.get(ref) is not None:
                return False
            unit.event_id = event_id
            operation(unit)
            unit.put(ref, {'received': time.time()})
            return True
        return atomic(self.client, insert)

    def monitor(self, monitor):
        return self.root.collection('monitors').document(digest(monitor))

    def save(self, monitor, sample, recorded, connection=None):
        unit = connection
        ref = self.monitor(monitor)
        current = unit.get(ref) or {}
        latest = current.get('recorded')
        event_id = digest(unit.event_id)
        unit.put(ref.collection('samples').document(event_id),
                 {'recorded': recorded, 'payload': sample})
        if latest is not None and recorded <= latest:
            return
        unit.put(ref, {**current, 'recorded': recorded, 'latest': sample})
        if sample['status'] == 'interrupted':
            return
        ping, dns = sample['ping'], sample['dns']
        conditions = {
            'Ping check failed': ping['status'] in ('error', 'unreachable'),
            'DNS check failed': dns['status'] == 'error',
            'High latency': None if ping['latency_ms'] is None else ping['latency_ms'] > 100,
            'Packet loss': None if ping['packet_loss_percent'] is None else ping['packet_loss_percent'] > 0,
            'Slow DNS': None if dns['resolution_ms'] is None else dns['resolution_ms'] > 250,
        }
        active = current.get('active', {})
        for kind, condition in conditions.items():
            incident = active.get(kind)
            if condition:
                incident = {**(incident or dict(id=digest(unit.event_id + kind), kind=kind,
                            opened=recorded, resolved=None)), 'last_seen': recorded}
                active[kind] = incident
            elif condition is False and incident:
                incident = {**incident, 'resolved': recorded}
                del active[kind]
            else:
                continue
            unit.put(ref.collection('incidents').document(incident['id']), incident)
        unit.put(ref, {'recorded': recorded, 'latest': sample, 'active': active})

    def history(self, monitor, hours, now=None):
        from google.cloud.firestore_v1.base_query import FieldFilter
        now = time.time() if now is None else now
        since = now - hours * 3600
        ref = self.monitor(monitor)
        current = read(ref) or {}
        # Bounded response and read cost; caller can see that history was truncated.
        rows = list(ref.collection('samples').where(filter=FieldFilter('recorded', '>=', since))
                    .order_by('recorded', direction='DESCENDING').limit(5001).stream())
        samples = [row.to_dict()['payload'] for row in reversed(rows[:5000])]
        resolved = [row.to_dict() for row in ref.collection('incidents')
                    .where(filter=FieldFilter('resolved', '>=', since))
                    .order_by('resolved', direction='DESCENDING').limit(100).stream()]
        incidents = list(current.get('active', {}).values()) + resolved
        incidents.sort(key=lambda i: (i['resolved'] is not None, -i['opened']))
        return dict(samples=samples, latest=current.get('latest'), incidents=incidents[:100],
                    window_start=since, window_end=now, truncated=len(rows) > 5000)

    def save_devices(self, scan, connection=None):
        ref = self.root.collection('networks').document(digest(scan['network']['key']))
        previous = connection.get(ref)
        if previous and scan['scanned_at'] <= previous['scanned_at']:
            return previous
        identity = lambda d: d['mac'] or d['ip']
        devices = {identity(d): {**d, 'evidence': 'Not detected this scan'}
                   for d in (previous or {}).get('devices', [])}
        for device in scan['devices']:
            old = devices.get(identity(device), {})
            devices[identity(device)] = {**device, 'last_response': device['last_response'] or old.get('last_response')}
        value = {**scan, 'devices': list(devices.values())}
        connection.put(ref, value)
        return value

    def request_scan(self):
        # Positive int preserves the existing wire format and is below JS's safe
        # integer limit. Agent-scoped command documents prevent cross-agent reads.
        ref = self.root.collection('commands').document('scan')
        def request(unit):
            value = unit.get(ref) or {}
            if value.get('pending'):
                return value['id']
            value = {'id': secrets.randbelow(2**52 - 1) + 1, 'pending': True}
            unit.put(ref, value)
            return value['id']
        return atomic(self.client, request)

    def pending_scan(self):
        value = read(self.root.collection('commands').document('scan')) or {}
        return value.get('id') if value.get('pending') else None

    def complete_scan(self, request_id, db):
        ref = self.root.collection('commands').document('scan')
        value = db.get(ref)
        if not value or value['id'] != request_id:
            return False
        db.put(ref, {**value, 'pending': False})
        return True

    def device_history(self):
        state = self.state()
        ref = self.root.collection('networks').document(digest(state['network_key'])) if state.get('network_key') else None
        scan = read(ref) if ref else None
        return {**(scan or dict(devices=[], scanned_at=None)), 'scanning': False,
                'scan_pending': self.pending_scan() is not None, 'error': state.get('discovery_error')}
