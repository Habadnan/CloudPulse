"""Cloud safety and adapter mechanics; no Google SDK or network required."""
import os
from unittest import TestCase
from unittest.mock import patch, Mock
from fastapi.testclient import TestClient
from backend.settings import Settings
from backend.app import create_app
from backend.firestore import UnitOfWork
from backend.tests.helpers import OPERATOR_TOKEN
from tempfile import TemporaryDirectory
from pathlib import Path


class CloudSettingsTests(TestCase):
    def test_cloud_run_refuses_sqlite_and_emulator(self):
        for env in ({'K_SERVICE': 'test'}, {'K_SERVICE': 'test', 'CLOUDPULSE_STORAGE': 'firestore'},
                    {'K_SERVICE': 'test', 'CLOUDPULSE_STORAGE': 'firestore',
                     'CLOUDPULSE_PUBLIC_ORIGIN': 'https://api.example.com',
                     'CLOUDPULSE_GCP_PROJECT': 'demo-test', 'FIRESTORE_EMULATOR_HOST': 'localhost:8080'}):
            with self.subTest(env=env), patch.dict(os.environ, env, clear=True):
                with self.assertRaises(ValueError): Settings.from_environment()

    def test_invalid_storage_and_origin_fail_closed(self):
        for env in ({'CLOUDPULSE_STORAGE':'unknown'}, {'CLOUDPULSE_STORAGE':'firestore'},
                    *({'CLOUDPULSE_PUBLIC_ORIGIN': value} for value in
                      ('http://api.example.com', 'https://user:password@api.example.com',
                       'https://api.example.com/path', 'https://api.example.com:444'))):
            with self.subTest(env=env), patch.dict(os.environ, env, clear=True):
                with self.assertRaises(ValueError): Settings.from_environment()

    def test_explicit_origin_does_not_trust_forwarded_headers(self):
        with TemporaryDirectory() as directory, patch.dict(os.environ,
                {'CLOUDPULSE_PUBLIC_ORIGIN':'https://api.example.com'}, clear=True):
            app = create_app(Path(directory)/'test.db', operator_token=OPERATOR_TOKEN)
            with TestClient(app, base_url='https://api.example.com', headers={
                    'Authorization':'Bearer '+OPERATOR_TOKEN, 'X-CloudPulse':'dashboard'}) as client:
                body={'name':'test','location':'home'}
                self.assertEqual(client.post('/api/v1/enrollments',json=body,
                    headers={'Origin':'https://api.example.com'}).status_code,201)
                self.assertEqual(client.post('/api/v1/enrollments',json=body,
                    headers={'Origin':'https://evil.example','X-Forwarded-Host':'evil.example'}).status_code,403)
                self.assertEqual(client.get('/healthz',headers={'Host':'evil.example'}).status_code,400)
                self.assertEqual(client.get('/api/v1/agents',headers={'Authorization':''}).status_code,401)

    def test_buffer_reads_before_sdk_writes_and_preserves_read_your_writes(self):
        transaction = Mock(); ref = Mock(path='agents/a'); ref.get.return_value.to_dict.return_value={'n':1}
        unit=UnitOfWork(transaction)
        self.assertEqual(unit.get(ref), {'n':1})
        unit.put(ref, {'n':2})
        self.assertEqual(unit.get(ref), {'n':2})
        transaction.set.assert_not_called()
        unit.flush()
        ref.get.assert_called_once_with(transaction=transaction)
        transaction.set.assert_called_once_with(ref, {'n':2})

    def test_document_budget_fails_before_any_sdk_write(self):
        from fastapi import HTTPException
        transaction=Mock();unit=UnitOfWork(transaction)
        with self.assertRaises(HTTPException) as error:
            unit.put(Mock(path='inventory/test'), {'payload':'x'*800001})
        self.assertEqual(error.exception.status_code,413)
        transaction.set.assert_not_called()

    def test_entrypoint_honors_port(self):
        from backend.serve import main
        with patch.dict(os.environ, {'PORT':'8080'}), patch('backend.serve.uvicorn.run') as run:
            main()
            self.assertEqual(run.call_args.kwargs['port'],8080)
            self.assertFalse(run.call_args.kwargs['proxy_headers'])
