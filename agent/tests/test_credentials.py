from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from uuid import uuid4
import os
import secrets
import unittest
from agent.transport import Outbox
from cloudpulse.credentials import read_private, write_private, validate_api_url


class CredentialTests(unittest.TestCase):
    def test_private_files_refuse_overwrite_and_insecure_permissions(self):
        with TemporaryDirectory() as directory:
            path=Path(directory)/'private.json';value={'token':secrets.token_urlsafe(32)}
            write_private(path,value)
            self.assertEqual(path.stat().st_mode & 0o777,0o600)
            self.assertEqual(read_private(path),value)
            with self.assertRaises(FileExistsError):write_private(path,{'token':'replacement'})
            self.assertEqual(read_private(path),value)
            path.chmod(0o644)
            with self.assertRaises(ValueError):read_private(path)
            link=Path(directory)/'link';link.symlink_to(path)
            with self.assertRaises(OSError):read_private(link)

    def test_credentials_reject_nonlocal_destinations(self):
        for value in ('http://example.com','https://example.com/api','http://localhost@evil.example',
                      'http://localhost/api','http://localhost:bad'):
            with self.subTest(url=value),self.assertRaises(ValueError):validate_api_url(value)
        self.assertEqual(validate_api_url('https://api.example.com/'), 'https://api.example.com')
        self.assertEqual(validate_api_url('http://127.0.0.1:3000/'),'http://127.0.0.1:3000')

    def test_outbox_binding_prevents_identity_or_endpoint_reassignment(self):
        with TemporaryDirectory() as directory:
            path=Path(directory)/'out.sqlite3';agent_id=str(uuid4())
            Outbox(path,agent_id,'http://localhost:3000').put('/api/v1/metrics',{'event_id':'event'})
            Outbox(path,agent_id,'http://localhost:3000')
            for owner,url in ((str(uuid4()),'http://localhost:3000'),(agent_id,'http://localhost:3001')):
                with self.assertRaises(ValueError):Outbox(path,owner,url)
            with closing(Outbox(path).connect()) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM outbox').fetchone()[0],1)

    def test_unassigned_nonempty_outbox_is_not_adopted(self):
        with TemporaryDirectory() as directory:
            path=Path(directory)/'legacy.sqlite3';Outbox(path).put('/api/v1/metrics',{'legacy':True})
            with self.assertRaisesRegex(ValueError,'Legacy outbox'):
                Outbox(path,str(uuid4()),'http://localhost:3000')

    def test_authentication_failures_keep_pending_events_retriable(self):
        with TemporaryDirectory() as directory:
            outbox=Outbox(Path(directory)/'out.sqlite3');outbox.put('/api/v1/metrics',{'event_id':'event'})
            for code in (401,403):
                def rejected(*args):raise HTTPError('http://localhost',code,'denied',{},None)
                with self.assertRaises(HTTPError):outbox.deliver_one('http://localhost',rejected)
                with closing(outbox.connect()) as db:
                    self.assertIsNone(db.execute('SELECT error FROM outbox').fetchone()[0])
            self.assertTrue(outbox.deliver_one('http://localhost',lambda *args:{'accepted':True}))
