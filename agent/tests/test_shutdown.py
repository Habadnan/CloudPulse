"""Signal integration checks with synthetic probes and temporary outboxes."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import signal
import sqlite3
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
CHILD = '''
import sys,time
from unittest.mock import patch
from agent import run
from cloudpulse.credentials import write_private
from uuid import uuid4
import secrets

def ping(host, **kwargs):
    print('PROBE_STARTED', flush=True)
    time.sleep(1.3)
    return dict(target=host,status='healthy',latency_ms=1,packet_loss_percent=0)

def dns(host, **kwargs):
    return dict(target=host,status='healthy',resolution_ms=1,addresses=['127.0.0.1'])

with patch.object(run,'ping_check',ping), patch.object(run,'dns_check',dns), \\
     patch.object(run,'request',return_value={'scan_request':None}), \\
     patch.object(run,'upload_loop',side_effect=lambda outbox,base,stop,sender:stop.wait()), \
     patch.object(run,'print',create=True):
    credential_path=sys.argv[1]+'.credentials.json'
    write_private(credential_path,dict(agent_id=str(uuid4()),token=secrets.token_urlsafe(32),location='home',api_url='http://127.0.0.1:3000'))
    sys.argv=['agent.run','--credentials',credential_path,'--no-devices','--outbox',sys.argv[1],
              '--ping-host','127.0.0.1','--dns-host','localhost']
    run.main()
'''


class ShutdownTests(unittest.TestCase):
    def test_sigint_and_sigterm_preserve_inflight_sample(self):
        for sig in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(signal=sig), TemporaryDirectory() as directory:
                path=Path(directory)/'outbox.sqlite3'
                process=subprocess.Popen([sys.executable,'-B','-c',CHILD,str(path)],cwd=ROOT,
                    env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},
                    stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
                try:
                    # Read readiness without an unbounded blocking readline.
                    import selectors
                    with selectors.DefaultSelector() as selector:
                        selector.register(process.stdout,selectors.EVENT_READ)
                        self.assertTrue(selector.select(timeout=5),'No probe readiness output')
                        self.assertEqual(process.stdout.readline().strip(),'PROBE_STARTED')
                    process.send_signal(sig)
                    output,error=process.communicate(timeout=8)
                    self.assertEqual(process.returncode,0,error+output)
                    with closing(sqlite3.connect(path)) as db:
                        rows=db.execute("SELECT payload FROM outbox WHERE path='/api/v1/metrics'").fetchall()
                    self.assertEqual(len(rows),1,'In-flight sample must be durable before exit')
                    self.assertEqual(json.loads(rows[0][0])['ping']['latency_ms'],1)
                finally:
                    if process.poll() is None:process.kill()
                    process.communicate()

    def test_worker_failure_stops_and_joins_other_workers(self):
        import threading
        from agent.run import run_workers
        stop=threading.Event();finished=threading.Event()
        def fail():raise RuntimeError('injected worker failure')
        def other():stop.wait();finished.set()
        with self.assertRaisesRegex(RuntimeError,'injected worker failure'):
            run_workers([other,fail],stop)
        self.assertTrue(finished.is_set())
