from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4
from urllib.error import URLError
from fastapi.testclient import TestClient
from backend.app import create_app
from agent.transport import Outbox
from backend.tests.helpers import OPERATOR_TOKEN, enroll, headers


def metric(latency=20):
    return dict(event_id=str(uuid4()), timestamp=datetime.now(timezone.utc).isoformat(),
        ping=dict(target='1.1.1.1', status='healthy', latency_ms=latency, packet_loss_percent=0),
        dns=dict(target='example.com', status='healthy', resolution_ms=10, addresses=['1.2.3.4']))


class APITests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / 'api.sqlite3'
        app = create_app(self.db, operator_token=OPERATOR_TOKEN)
        self.credentials = enroll(app)
        self.client = TestClient(app, headers=headers(self.credentials))
        self.addCleanup(self.client.close)

    def test_ingestion_deduplication_restart_and_incidents(self):
        event = metric(150)
        self.assertEqual(self.client.post('/api/v1/metrics', json=event).status_code, 200)
        self.assertTrue(self.client.post('/api/v1/metrics', json=event).json()['duplicate'])
        self.assertEqual(len(self.client.get('/api/v1/history').json()['samples']), 1)
        self.client.post('/api/v1/metrics', json=metric())
        with TestClient(create_app(self.db, operator_token=OPERATOR_TOKEN), headers=headers(self.credentials)) as restarted:
            self.assertEqual(len(restarted.get('/api/v1/history').json()['samples']), 2)
            self.assertIsNotNone(restarted.get('/api/v1/incidents').json()['incidents'][0]['resolved'])

    def test_validation_and_cross_origin_requests(self):
        event = metric(-1)
        self.assertEqual(self.client.post('/api/v1/metrics', json=event).status_code, 422)
        self.assertEqual(self.client.post('/api/v1/metrics', json=metric(), headers={'Origin':'https://example.com'}).status_code, 403)
        self.assertEqual(self.client.get('/api/v1/history?window=bogus').status_code, 422)
        self.assertEqual(self.client.get('/api/v1/history', headers={'Host':'evil.example'}).status_code, 400)

    def test_scan_command_completion_and_persisted_devices(self):
        command = self.client.post('/api/v1/devices/scan').json()['request_id']
        self.assertEqual(self.client.post('/api/v1/devices/scan').json()['request_id'], command)
        self.assertEqual(self.client.get('/api/v1/agent/commands').json()['scan_request'], command)
        scan = dict(network=dict(interface='en0', gateway='192.168.1.1', address='192.168.1.2', mac=None, cidr='192.168.1.0/24', key='local'),
                    devices=[], scanned_at=100, note='test')
        event = dict(event_id=str(uuid4()), scan=scan, request_id=command)
        self.assertEqual(self.client.post('/api/v1/devices', json=event).status_code, 200)
        self.assertIsNone(self.client.get('/api/v1/agent/commands').json()['scan_request'])
        self.assertEqual(self.client.get('/api/v1/devices').json()['scanned_at'], 100)
        with TestClient(create_app(self.db, operator_token=OPERATOR_TOKEN), headers=headers(self.credentials)) as restarted:
            self.assertEqual(restarted.get('/api/v1/devices').json()['network']['key'], 'local')

    def test_outbox_survives_failure_and_ambiguous_delivery(self):
        path = Path(self.temp.name) / 'outbox.sqlite3'
        outbox = Outbox(path)
        event = metric()
        outbox.put('/api/v1/metrics', event)
        def unavailable(*args):
            raise URLError('offline')
        with self.assertRaises(URLError):
            outbox.deliver_one('http://localhost', unavailable)
        def delivered_but_response_lost(base, route, payload):
            self.client.post(route, json=payload)
            raise URLError('response lost')
        with self.assertRaises(URLError):
            Outbox(path).deliver_one('http://localhost', delivered_but_response_lost)
        def sender(base, route, payload):
            return self.client.post(route, json=payload).json()
        self.assertTrue(Outbox(path).deliver_one('http://localhost', sender))
        self.assertFalse(Outbox(path).deliver_one('http://localhost', sender))
        self.assertEqual(len(self.client.get('/api/v1/history').json()['samples']), 1)
