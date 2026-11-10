"""Real SDK + local emulator integration. Explicitly refuse live cloud access.

FIRESTORE_EMULATOR_HOST=127.0.0.1:8085 python -B -m unittest discover -s backend/integration_tests -v
Each test uses a new demo project. No production database is ever cleared.
"""
import os
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from unittest.mock import patch
from uuid import uuid4
from fastapi.testclient import TestClient
from backend.app import create_app
from backend.tests.helpers import OPERATOR_TOKEN, enroll, headers
from backend.tests.test_api import metric
from backend.tests.test_regressions import scan_event


@unittest.skipUnless(os.getenv('FIRESTORE_EMULATOR_HOST'), 'Local Firestore emulator not configured')
class FirestoreTests(unittest.TestCase):
    def setUp(self):
        host=os.environ['FIRESTORE_EMULATOR_HOST']
        if host.split(':')[0] not in ('localhost','127.0.0.1'):
            self.fail('Tests refuse non-loopback emulator endpoints')
        self.env=patch.dict(os.environ, {'CLOUDPULSE_STORAGE':'firestore',
            'CLOUDPULSE_GCP_PROJECT':'demo-cp-'+uuid4().hex[:16],
            'CLOUDPULSE_FIRESTORE_DATABASE':'(default)', 'FIRESTORE_EMULATOR_HOST':host}, clear=True)
        self.env.start();self.addCleanup(self.env.stop)
        self.app=create_app(operator_token=OPERATOR_TOKEN)
        self.a=enroll(self.app);self.b=enroll(self.app,location='shop')
        self.ca=TestClient(self.app,headers=headers(self.a));self.cb=TestClient(self.app,headers=headers(self.b))
        self.admin=TestClient(self.app,headers={'X-CloudPulse':'dashboard','Authorization':'Bearer '+OPERATOR_TOKEN})
        for client in (self.ca,self.cb,self.admin):self.addCleanup(client.close)

    def test_isolation_deduplication_incidents_and_restart(self):
        event=metric(150)
        for client in (self.ca,self.cb):
            response=client.post('/api/v1/metrics',json=event)
            self.assertEqual(response.status_code,200,response.text)
            self.assertFalse(response.json()['duplicate'])
            self.assertTrue(client.post('/api/v1/metrics',json=event).json()['duplicate'])
        self.ca.post('/api/v1/metrics',json=metric())
        a=self.ca.get('/api/v1/history').json();b=self.cb.get('/api/v1/history').json()
        self.assertEqual(len(a['samples']),2);self.assertEqual(len(b['samples']),1)
        self.assertIsNotNone(a['incidents'][0]['resolved']);self.assertIsNone(b['incidents'][0]['resolved'])
        self.assertEqual(self.ca.get('/api/v1/history',params={'agent_id':self.b['agent_id']}).status_code,403)
        with TestClient(create_app(operator_token=OPERATOR_TOKEN),headers=headers(self.a)) as restarted:
            self.assertEqual(len(restarted.get('/api/v1/history').json()['samples']),2)

    def test_concurrent_duplicate_and_single_use_enrollment(self):
        event=metric()
        def upload(_):
            with TestClient(self.app,headers=headers(self.a)) as client:
                return client.post('/api/v1/metrics',json=event).json()['duplicate']
        with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(upload,range(4)))
        self.assertEqual(results.count(False),1)
        self.assertEqual(len(self.ca.get('/api/v1/history').json()['samples']),1)
        invitation=self.admin.post('/api/v1/enrollments',json={'name':'race','location':'home'}).json()
        def exchange(_):
            with TestClient(self.app,headers={'X-CloudPulse':'agent'}) as client:
                return client.post('/api/v1/enroll',json={'enrollment_token':invitation['enrollment_token']}).status_code
        with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(exchange,range(4)))
        self.assertEqual(sorted(results),[201,401,401,401])

    def test_late_equal_and_interrupted_observations(self):
        now=datetime.now(timezone.utc)
        first=metric(150);first['timestamp']=(now-timedelta(seconds=60)).isoformat()
        self.ca.post('/api/v1/metrics',json=first)
        for seconds,interrupted in ((90,False),(60,False),(30,True)):
            event=metric();event.update(timestamp=(now-timedelta(seconds=seconds)).isoformat(),interrupted=interrupted)
            self.assertEqual(self.ca.post('/api/v1/metrics',json=event).status_code,200)
        history=self.ca.get('/api/v1/history').json()
        self.assertEqual(len(history['samples']),4)
        self.assertIsNone(history['incidents'][0]['resolved'])
        self.ca.post('/api/v1/metrics',json=metric())
        self.assertIsNotNone(self.ca.get('/api/v1/history').json()['incidents'][0]['resolved'])

    def test_scan_ownership_and_transaction_rollback(self):
        command=self.admin.post('/api/v1/devices/scan',params={'agent_id':self.b['agent_id']}).json()['request_id']
        event=scan_event();event['request_id']=command
        self.assertEqual(self.ca.post('/api/v1/devices',json=event).status_code,403)
        self.assertEqual(self.ca.get('/api/v1/devices').json()['devices'],[])
        self.assertEqual(self.cb.post('/api/v1/devices',json=event).status_code,200)
        self.assertIsNone(self.cb.get('/api/v1/agent/commands').json()['scan_request'])
        self.assertEqual(len(self.cb.get('/api/v1/devices').json()['devices']),1)
        del event['request_id']
        self.assertFalse(self.ca.post('/api/v1/devices',json=event).json()['duplicate'])

    def test_heartbeat_revocation_and_anonymous_access(self):
        self.ca.post('/api/v1/heartbeat')
        self.assertTrue(self.ca.get('/api/v1/health').json()['agent_online'])
        self.assertFalse(self.cb.get('/api/v1/health').json()['agent_online'])
        self.assertEqual(self.admin.post('/api/v1/agents/'+self.a['agent_id']+'/revoke').status_code,200)
        for path in ('/api/v1/metrics','/api/v1/heartbeat'):
            self.assertEqual(self.ca.post(path,json=metric() if path.endswith('metrics') else {}).status_code,401)
        self.assertEqual(self.admin.get('/api/v1/agents',headers={'Authorization':''}).status_code,401)
        self.assertEqual(self.admin.get('/api/v1/history',params={'agent_id':'bad/path'}).status_code,404)

    def test_expired_invitation_and_hash_only_credentials(self):
        from backend.firestore import create_client
        from backend.registry import digest
        client=create_client(os.environ['CLOUDPULSE_GCP_PROJECT'],'(default)');self.addCleanup(client.close)
        invitation=self.admin.post('/api/v1/enrollments',json={'name':'expired','location':'home'}).json()
        ref=client.collection('enrollments').document(digest(invitation['enrollment_token']))
        ref.update({'expires_at':0})
        self.assertEqual(self.admin.post('/api/v1/enroll',json={'enrollment_token':invitation['enrollment_token']}).status_code,401)
        dump=json.dumps([doc.to_dict() for name in ('agents','credentials','enrollments') for doc in client.collection(name).stream()])
        for secret in (self.a['token'], self.b['token'],OPERATOR_TOKEN,invitation['enrollment_token']):
            self.assertNotIn(secret,dump)
