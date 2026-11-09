"""Loopback-only process integration and offline recovery using temporary files.

Run with the installed project Python: .venv/bin/python -B scripts/smoke_local.py
Never scans the LAN; leaves existing databases and running services alone.
"""
from contextlib import closing
import json
import os
from pathlib import Path
import signal
import socket
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.request import urlopen, Request
from urllib.error import URLError

ROOT = Path(__file__).resolve().parents[1]


def wait_for(check, seconds=45):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        result=check()
        if result:return result
        time.sleep(.2)
    raise AssertionError('Smoke test deadline exceeded')


def stop(process, allow_sigterm=False):
    if process is None:return
    if process.poll() is None:process.send_signal(signal.SIGTERM)
    try:process.wait(timeout=25)
    except subprocess.TimeoutExpired:
        process.kill();process.wait()
        raise AssertionError('Graceful shutdown deadline exceeded')
    allowed=(0,-signal.SIGTERM) if allow_sigterm else (0,)
    assert process.returncode in allowed, f'Process failed: {process.returncode}'


def main():
    with TemporaryDirectory(prefix='cloudpulse-phase2-') as directory:
        folder=Path(directory)
        database=folder/'api.sqlite3';outbox=folder/'outbox.sqlite3'
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        base=f'http://127.0.0.1:{port}'
        operator_file=folder/'operator.json'
        subprocess.run([sys.executable,'-B','-m','backend.manage','init','--operator-file',str(operator_file)],
                       cwd=ROOT,check=True,capture_output=True,text=True)
        env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','CLOUDPULSE_OPERATOR_TOKEN_FILE':str(operator_file)}
        credential_file=folder/'agent.credentials.json'
        credential=None
        api=agent=None
        with (folder/'process.log').open('w+') as log:
            def launch(*args):
                return subprocess.Popen([sys.executable,'-B',*args],cwd=ROOT,env=env,stdout=log,stderr=log)
            def start_api():
                return launch('-m','dashboard.server','--port',str(port),'--db',str(database))
            def start_agent():
                return launch('-m','agent.run','--credentials',str(credential_file),'--api-url',base,'--outbox',str(outbox),
                    '--ping-host','127.0.0.1','--dns-host','localhost','--interval','1','--no-devices')
            def get(path):
                try:
                    with urlopen(Request(base+path,headers={'Authorization':'Bearer '+credential['token']} if credential else {}),timeout=2) as response:return json.load(response)
                except (URLError,TimeoutError):return None
            def queued():
                if not outbox.exists():return []
                with closing(sqlite3.connect(outbox)) as db:
                    return db.execute('SELECT payload FROM outbox WHERE error IS NULL').fetchall()
            try:
                api=start_api();wait_for(lambda:get('/healthz'))
                invitation=folder/'invitation.json'
                subprocess.run([sys.executable,'-B','-m','backend.manage','invite','--operator-file',str(operator_file),
                    '--api-url',base,'--name','Smoke agent','--location','smoke','--output',str(invitation)],
                    cwd=ROOT,env=env,check=True,capture_output=True,text=True)
                subprocess.run([sys.executable,'-B','-m','agent.enroll','--api-url',base,
                    '--enrollment-file',str(invitation),'--credentials',str(credential_file)],
                    cwd=ROOT,env=env,check=True,capture_output=True,text=True)
                credential=json.loads(credential_file.read_text())
                assert credential_file.stat().st_mode & 0o777 == 0o600
                agent=start_agent()
                history=wait_for(lambda:(get('/api/v1/history') or {}).get('samples'))
                assert history[-1]['ping']['status']=='healthy',history[-1]
                assert history[-1]['dns']['status']=='healthy',history[-1]
                assert get('/api/v1/health')['agent_online']
                print('PASS: private CLI enrollment, heartbeat, real loopback ping/resolver -> authenticated HTTP -> SQLite',flush=True)
                stop(api, allow_sigterm=True);api=None
                wait_for(queued)
                stop(agent);agent=None
                pending=[json.loads(row[0])['event_id'] for row in queued()]
                assert pending,'Expected persisted offline events'
                api=start_api();wait_for(lambda:get('/api/v1/health'))
                agent=start_agent()
                def received():
                    with closing(sqlite3.connect(database)) as db:
                        ids={json.loads(row[0])[1] for row in db.execute('SELECT id FROM received_events')}
                    return set(pending)<=ids
                wait_for(received)
                stop(agent);agent=None
                with closing(sqlite3.connect(database)) as db:
                    assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
                print(f'PASS: {len(pending)} queued events survived agent/API restart and were accepted',flush=True)
                subprocess.run([sys.executable,'-B','-m','backend.manage','revoke','--operator-file',str(operator_file),
                    '--api-url',base,'--agent-id',credential['agent_id']],cwd=ROOT,env=env,check=True,capture_output=True,text=True)
                assert get('/api/v1/history') is None, 'Revoked agent still has access'
                print('PASS: graceful SIGTERM, database integrity, and operator revocation CLI',flush=True)
            except BaseException:
                log.flush();log.seek(0);print(log.read()[-6000:],file=sys.stderr)
                raise
            finally:
                try:stop(agent)
                finally:stop(api, allow_sigterm=True)


if __name__=='__main__':main()
