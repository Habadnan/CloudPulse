"""Local correctness regressions; no network probes or existing databases."""
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
import sqlite3
import unittest

from fastapi.testclient import TestClient
from backend.app import create_app
from backend.tests.test_api import metric
from backend.tests.helpers import OPERATOR_TOKEN, enroll, headers
from dashboard.storage import Store


def scan_event():
    now = datetime.now(timezone.utc).timestamp()
    return dict(event_id=str(uuid4()), scan=dict(
        network=dict(interface='en0', gateway='192.168.1.1', address='192.168.1.2',
                     mac=None, cidr='192.168.1.0/24', key='local'),
        devices=[dict(ip='192.168.1.3', mac='aa:bb:cc:dd:ee:ff', hostname=None,
                      role='Device', evidence='Ping reply', last_detected=now, last_response=now)],
        scanned_at=now, note='synthetic'))


class RegressionTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'api.sqlite3'
        self.app = create_app(self.path, operator_token=OPERATOR_TOKEN)
        self.credentials = enroll(self.app)
        self.client = TestClient(self.app, headers=headers(self.credentials))
        self.addCleanup(self.client.close)
        self.now = datetime.now(timezone.utc)

    def post_metric(self, seconds, latency=20, **changes):
        event = metric(latency)
        event.update(timestamp=(self.now + timedelta(seconds=seconds)).isoformat(), **changes)
        response = self.client.post('/api/v1/metrics', json=event)
        self.assertEqual(response.status_code, 200, response.text)
        return event

    def test_late_and_equal_samples_do_not_change_incidents_after_restart(self):
        self.post_metric(-60, 200)
        self.post_metric(-120)
        self.post_metric(-60)
        with TestClient(create_app(self.path, operator_token=OPERATOR_TOKEN), headers=headers(self.credentials)) as restarted:
            incidents = restarted.get('/api/v1/incidents').json()['incidents']
            self.assertEqual(len(incidents), 1)
            self.assertIsNone(incidents[0]['resolved'])
        self.post_metric(-30)
        self.post_metric(-90, 300)
        history = self.client.get('/api/v1/history').json()
        self.assertEqual(len(history['samples']), 5)
        self.assertEqual(len(history['incidents']), 1)
        self.assertGreaterEqual(history['incidents'][0]['resolved'], history['incidents'][0]['opened'])
        self.assertEqual(history['incidents'][0]['last_seen'], (self.now-timedelta(seconds=60)).timestamp())

    def test_interrupted_sample_does_not_resolve_incident(self):
        self.post_metric(-60, 200)
        self.post_metric(-30, interrupted=True)
        self.post_metric(-45)
        self.assertIsNone(self.client.get('/api/v1/incidents').json()['incidents'][0]['resolved'])
        self.post_metric(-10)
        self.assertIsNotNone(self.client.get('/api/v1/incidents').json()['incidents'][0]['resolved'])

    def test_interval_aware_health_and_separate_measurement_freshness(self):
        self.post_metric(0, interval=300)
        with patch('backend.app.time.time', return_value=self.now.timestamp()+100):
            self.assertEqual(self.client.post('/api/v1/heartbeat').status_code, 200)
            health = self.client.get('/api/v1/health').json()
            self.assertTrue(health['agent_online'])
            self.assertTrue(health['metrics_fresh'])
        with patch('backend.app.time.time', return_value=self.now.timestamp()+1000):
            health = self.client.get('/api/v1/health').json()
            self.assertFalse(health['agent_online'])
            self.assertFalse(health['metrics_fresh'])

    def test_old_upload_is_not_a_heartbeat_or_fresh_measurement(self):
        self.post_metric(-3600)
        health = self.client.get('/api/v1/health').json()
        self.assertFalse(health['agent_online'])
        self.assertFalse(health['metrics_fresh'])

    def test_late_metric_and_device_upload_do_not_overwrite_metric_configuration(self):
        self.post_metric(0, interval=300)
        self.post_metric(-60, interval=1)
        event = scan_event()
        event.update(interval=1)
        self.assertEqual(self.client.post('/api/v1/devices', json=event).status_code, 200)
        history = self.client.get('/api/v1/history').json()
        self.assertEqual(history['location'], 'home')
        self.assertEqual(history['interval'], 300)
        self.assertEqual(len(history['samples']), 2)

    def test_metric_semantics_rejected_without_writes(self):
        variants = [
            ('ping', {'status':'healthy', 'packet_loss_percent':100}),
            ('ping', {'status':'degraded', 'packet_loss_percent':0}),
            ('ping', {'status':'unreachable', 'packet_loss_percent':50, 'latency_ms':None}),
            ('ping', {'status':'error'}),
            ('dns', {'addresses':[]}),
            ('dns', {'addresses':['not-an-address']}),
            ('dns', {'status':'error'}),
        ]
        for field, change in variants:
            with self.subTest(field=field, change=change):
                event = metric();event[field].update(change)
                self.assertEqual(self.client.post('/api/v1/metrics', json=event).status_code, 422)
        self.assertEqual(self.client.get('/api/v1/history').json()['samples'], [])

    def test_network_and_scan_semantics(self):
        valid = scan_event()
        variants = []
        for key, value in [('gateway','bad'),('address','10.0.0.2'),('cidr','bad'),('mac','bad')]:
            event=deepcopy(valid);event['scan']['network'][key]=value;variants.append(event)
        for key,value in [('ip','192.168.2.2'),('mac','bad'),('last_response',valid['scan']['scanned_at']+1),('last_detected',valid['scan']['scanned_at']+1)]:
            event=deepcopy(valid);event['scan']['devices'][0][key]=value;variants.append(event)
        event=deepcopy(valid);event['scan']['scanned_at']+=1000;variants.append(event)
        event=deepcopy(valid);event['scan']['devices']*=2;variants.append(event)
        for index,event in enumerate(variants):
            with self.subTest(index=index):
                self.assertEqual(self.client.post('/api/v1/devices',json=event).status_code,422)
        self.assertEqual(self.client.post('/api/v1/devices',json=valid).status_code,200)

    def test_late_scan_keeps_latest_inventory_but_completes_command(self):
        event=scan_event()
        self.assertEqual(self.client.post('/api/v1/devices',json=event).status_code,200)
        command=self.client.post('/api/v1/devices/scan').json()['request_id']
        older=deepcopy(event);older.update(event_id=str(uuid4()),request_id=command)
        older['scan'].update(scanned_at=event['scan']['scanned_at']-60,devices=[])
        self.assertEqual(self.client.post('/api/v1/devices',json=older).status_code,200)
        inventory=self.client.get('/api/v1/devices').json()
        self.assertEqual(inventory['scanned_at'],event['scan']['scanned_at'])
        self.assertEqual(inventory['devices'][0]['evidence'],'Ping reply')
        self.assertIsNone(self.client.get('/api/v1/agent/commands').json()['scan_request'])

    def test_concurrent_duplicates_insert_once(self):
        event=metric()
        def send(_):
            with TestClient(self.app,headers=headers(self.credentials)) as client:
                response=client.post('/api/v1/metrics',json=event)
                self.assertEqual(response.status_code,200)
                return response.json()['duplicate']
        with ThreadPoolExecutor(max_workers=4) as pool:
            duplicates=list(pool.map(send,range(8)))
        self.assertEqual(duplicates.count(False),1)
        self.assertEqual(len(self.client.get('/api/v1/history').json()['samples']),1)

    def test_ingest_rolls_back_event_id_with_failed_write(self):
        store=Store(self.path)
        def fail(db):
            db.execute("INSERT INTO samples(monitor,recorded,payload) VALUES ('test',1,'{}')")
            raise RuntimeError('injected failure')
        with self.assertRaises(RuntimeError):store.ingest('rollback',fail)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM samples').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT count(*) FROM received_events').fetchone()[0],0)
