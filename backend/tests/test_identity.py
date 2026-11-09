"""Authentication, enrollment, isolation and revocation failure-path tests."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import sqlite3
import unittest

from fastapi.testclient import TestClient
from backend.app import create_app
from backend.registry import Registry
from backend.tests.helpers import OPERATOR_TOKEN, enroll, headers
from backend.tests.test_api import metric
from backend.tests.test_regressions import scan_event
from dashboard.storage import Store


class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.directory=TemporaryDirectory();self.addCleanup(self.directory.cleanup)
        self.path=Path(self.directory.name)/'test.sqlite3'
        self.app=create_app(self.path,operator_token=OPERATOR_TOKEN)
        self.a=enroll(self.app,location='home',name='Home')
        self.b=enroll(self.app,location='shop',name='Shop')
        self.admin=TestClient(self.app,headers={'X-CloudPulse':'dashboard','Authorization':'Bearer '+OPERATOR_TOKEN})
        self.ca=TestClient(self.app,headers=headers(self.a))
        self.cb=TestClient(self.app,headers=headers(self.b))
        for client in (self.admin,self.ca,self.cb):self.addCleanup(client.close)

    def test_all_data_routes_and_legacy_aliases_require_auth(self):
        with TestClient(self.app,headers={'X-CloudPulse':'agent'}) as anonymous:
            for path in ('/api/v1/history','/api/v1/incidents','/api/v1/devices','/api/v1/health',
                         '/api/v1/agents','/api/v1/agent/commands','/api/samples','/api/devices'):
                with self.subTest(path=path):self.assertEqual(anonymous.get(path).status_code,401)
            for path,body in (('/api/v1/metrics',metric()),('/api/v1/devices',scan_event()),
                              ('/api/v1/devices/scan',{}),('/api/devices/scan',{}),
                              ('/api/v1/heartbeat',{}),('/api/v1/enrollments',{'name':'x','location':'x'})):
                with self.subTest(path=path):self.assertEqual(anonymous.post(path,json=body).status_code,401)
            self.assertEqual(anonymous.get('/healthz').json(),{'status':'ok'})
            self.assertEqual(anonymous.get('/').status_code,200)

    def test_agent_cannot_impersonate_operator_or_change_location(self):
        self.assertEqual(self.ca.get('/api/v1/agents').status_code,403)
        self.assertEqual(self.ca.post('/api/v1/enrollments',json={'name':'x','location':'x'}).status_code,403)
        self.assertEqual(self.ca.post('/api/v1/agents/'+self.b['agent_id']+'/revoke').status_code,403)
        forged=metric();forged['location']='shop'
        self.assertEqual(self.ca.post('/api/v1/metrics',json=forged).status_code,403)
        forged=metric();forged['agent_id']=self.b['agent_id']
        self.assertEqual(self.ca.post('/api/v1/metrics',json=forged).status_code,422)
        self.assertEqual(self.admin.post('/api/v1/metrics',json=metric()).status_code,403)
        for path in ('/api/v1/history','/api/v1/devices','/api/v1/health','/api/v1/incidents'):
            self.assertEqual(self.ca.get(path,params={'agent_id':self.b['agent_id']}).status_code,403)
        self.assertEqual(self.ca.post('/api/v1/devices/scan',params={'agent_id':self.b['agent_id']}).status_code,403)

    def test_same_uuid_is_deduplicated_per_agent_with_isolated_history(self):
        event=metric(150)
        for client in (self.ca,self.cb):
            self.assertFalse(client.post('/api/v1/metrics',json=event).json()['duplicate'])
            self.assertTrue(client.post('/api/v1/metrics',json=event).json()['duplicate'])
        self.ca.post('/api/v1/metrics',json=metric())
        a=self.ca.get('/api/v1/history').json();b=self.cb.get('/api/v1/history').json()
        self.assertEqual(len(a['samples']),2);self.assertEqual(len(b['samples']),1)
        self.assertIsNotNone(a['incidents'][0]['resolved']);self.assertIsNone(b['incidents'][0]['resolved'])
        self.assertEqual(a['location'],'home');self.assertEqual(b['location'],'shop')
        self.assertEqual(self.admin.get('/api/v1/history').status_code,400)
        self.assertEqual(self.admin.get('/api/v1/history',params={'agent_id':self.b['agent_id']}).json()['agent_id'],self.b['agent_id'])

    def test_inventory_and_scan_commands_are_isolated(self):
        command=self.admin.post('/api/v1/devices/scan',params={'agent_id':self.b['agent_id']}).json()['request_id']
        self.assertIsNone(self.ca.get('/api/v1/agent/commands').json()['scan_request'])
        self.assertEqual(self.cb.get('/api/v1/agent/commands').json()['scan_request'],command)
        event=scan_event();event['request_id']=command
        self.assertEqual(self.ca.post('/api/v1/devices',json=event).status_code,403)
        self.assertEqual(self.ca.get('/api/v1/devices').json()['devices'],[])
        self.assertEqual(self.cb.post('/api/v1/devices',json=event).status_code,200)
        self.assertEqual(len(self.cb.get('/api/v1/devices').json()['devices']),1)
        self.assertEqual(self.ca.get('/api/v1/devices').json()['devices'],[])
        self.assertIsNone(self.cb.get('/api/v1/agent/commands').json()['scan_request'])
        other=scan_event();other['scan']['devices'][0]['hostname']='agent-a'
        self.ca.post('/api/v1/devices',json=other)
        self.assertIsNone(self.cb.get('/api/v1/devices').json()['devices'][0]['hostname'])

    def test_revocation_blocks_existing_credentials_but_preserves_operator_history(self):
        self.ca.post('/api/v1/metrics',json=metric())
        self.ca.post('/api/v1/heartbeat')
        self.assertEqual(self.admin.post('/api/v1/agents/'+self.a['agent_id']+'/revoke').status_code,200)
        self.assertEqual(self.ca.post('/api/v1/metrics',json=metric()).status_code,401)
        self.assertEqual(self.ca.post('/api/v1/heartbeat').status_code,401)
        self.assertEqual(self.ca.get('/api/v1/history').status_code,401)
        result=self.admin.get('/api/v1/history',params={'agent_id':self.a['agent_id']}).json()
        self.assertEqual(len(result['samples']),1)
        self.assertFalse(self.admin.get('/api/v1/health',params={'agent_id':self.a['agent_id']}).json()['agent_online'])
        self.assertEqual(self.cb.post('/api/v1/heartbeat').status_code,200)

    def test_enrollment_expires_and_is_single_use_even_concurrently(self):
        invitation=self.admin.post('/api/v1/enrollments',json={'name':'x','location':'x','ttl_seconds':30}).json()
        with patch('backend.registry.time.time',return_value=invitation['expires_at']+1):
            self.assertEqual(self.admin.post('/api/v1/enroll',json={'enrollment_token':invitation['enrollment_token']}).status_code,401)
        invitation=self.admin.post('/api/v1/enrollments',json={'name':'x','location':'x'}).json()
        def exchange(_):
            with TestClient(self.app,headers={'X-CloudPulse':'agent'}) as client:
                return client.post('/api/v1/enroll',json={'enrollment_token':invitation['enrollment_token']}).status_code
        with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(exchange,range(4)))
        self.assertEqual(results.count(201),1);self.assertEqual(results.count(401),3)
        with closing(sqlite3.connect(self.path)) as db:
            dump='\n'.join(db.iterdump())
        for secret in (self.a['token'],self.b['token'],OPERATOR_TOKEN,invitation['enrollment_token']):
            self.assertNotIn(secret,dump)

    def test_heartbeat_is_independent_of_samples_and_scoped(self):
        self.assertFalse(self.ca.get('/api/v1/health').json()['agent_online'])
        self.ca.post('/api/v1/heartbeat')
        state=self.ca.get('/api/v1/health').json()
        self.assertTrue(state['agent_online']);self.assertFalse(state['metrics_fresh'])
        self.assertFalse(self.cb.get('/api/v1/health').json()['agent_online'])
        with patch('backend.app.time.time',return_value=state['last_heartbeat']+91):
            self.assertFalse(self.ca.get('/api/v1/health').json()['agent_online'])
        self.assertEqual(self.ca.get('/api/v1/history').json()['samples'],[])

    def test_credentials_and_isolation_survive_backend_restart(self):
        self.cb.post('/api/v1/metrics',json=metric())
        with TestClient(create_app(self.path,operator_token=OPERATOR_TOKEN),headers=headers(self.b)) as client:
            self.assertEqual(len(client.get('/api/v1/history').json()['samples']),1)
        self.assertEqual(self.ca.get('/api/v1/history').json()['samples'],[])

    def test_legacy_data_is_preserved_but_never_implicitly_assigned(self):
        store=Store(self.path)
        with closing(store.connect()) as db,db:
            db.execute("INSERT INTO samples(monitor,recorded,payload) VALUES ('legacy',1,'{}')")
        self.assertEqual(self.ca.get('/api/v1/history').json()['samples'],[])
        with closing(store.connect()) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM samples WHERE monitor='legacy'").fetchone()[0],1)

    def test_startup_fails_closed_without_operator_configuration(self):
        with patch.dict('os.environ',{},clear=True):
            with self.assertRaisesRegex(RuntimeError,'CLOUDPULSE_OPERATOR_TOKEN_FILE'):
                create_app(Path(self.directory.name)/'unconfigured.db')
        self.assertFalse((Path(self.directory.name)/'unconfigured.db').exists())
