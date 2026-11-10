"""Verify an already-built image using disposable, network-isolated Docker resources.

Run: python3 scripts/smoke_docker.py cloudpulse-backend:dev
No ports or host directories are exposed. Only this script's unique resources
are removed. The image is retained for review.
"""
import json
import subprocess
import sys
import time
from uuid import uuid4


def docker(*args, input=None):
    return subprocess.run(['docker', *args], input=input, text=True,
                          capture_output=True, check=True, timeout=60).stdout.strip()


CHECK = r'''
import json,os,sys,urllib.request,urllib.error
from pathlib import Path
from datetime import datetime,timezone
from uuid import uuid4
operator=json.loads(Path('/config/operator.json').read_text())['token']
token=operator

def request(path,body=None,headers=None):
    data=None if body is None else json.dumps(body).encode()
    req=urllib.request.Request('http://127.0.0.1:3000'+path,data=data,
        headers={'Content-Type':'application/json','X-CloudPulse':'agent','Authorization':'Bearer '+token,**(headers or {})})
    try:
        with urllib.request.urlopen(req,timeout=5) as response:
            return response.status,response.read()
    except urllib.error.HTTPError as exc:
        return exc.code,exc.read()

assert os.getuid()!=0
expected={'backend/settings.py','backend/firestore.py','backend/serve.py','backend/app.py','backend/models.py','backend/registry.py','backend/requirements.txt','backend/requirements-cloud.txt',
          'cloudpulse/status.py','cloudpulse/credentials.py','dashboard/storage.py','dashboard/index.html'}
actual={str(p.relative_to('/app')) for p in Path('/app').rglob('*') if p.is_file()}
assert actual==expected,('Unexpected image contents',actual-expected)

assert request('/healthz')[0]==200
assert request('/api/v1/history',headers={'Authorization':''})[0]==401
assert request('/')[0]==200
if sys.argv[1]=='ingest':
    code,body=request('/api/v1/enrollments',{'name':'Docker smoke','location':'home'})
    assert code==201,(code,body)
    code,body=request('/api/v1/enroll',{'enrollment_token':json.loads(body)['enrollment_token']})
    assert code==201,(code,body)
    credentials=json.loads(body)
    from cloudpulse.credentials import write_private
    write_private('/data/test.credentials.json',credentials)
    token=credentials['token']
    assert request('/api/v1/heartbeat',{})[0]==200
    event=dict(event_id=str(uuid4()),timestamp=datetime.now(timezone.utc).isoformat(),
        ping=dict(target='1.1.1.1',status='healthy',latency_ms=10,packet_loss_percent=0),
        dns=dict(target='example.com',status='healthy',resolution_ms=1,addresses=['127.0.0.1']))
    code,body=request('/api/v1/metrics',event);assert code==200,(code,body)
    assert json.loads(request('/api/v1/metrics',event)[1])['duplicate']
    event['ping']['packet_loss_percent']=100
    assert request('/api/v1/metrics',event)[0]==422
    assert request('/api/v1/devices/scan',{}, {'Origin':'https://invalid.example'})[0]==403
    assert request('/api/v1/health',headers={'Host':'invalid.example'})[0]==400
token=json.loads(Path('/data/test.credentials.json').read_text())['token']
history=json.loads(request('/api/v1/history')[1])
assert len(history['samples'])==1,history
assert history['latest']['ping']['latency_ms']==10
print(json.dumps({'mode':sys.argv[1],'samples':len(history['samples']),'uid':os.getuid(),'result':'PASS'}))
'''


def main():
    image=sys.argv[1] if len(sys.argv)>1 else 'cloudpulse-backend:dev'
    suffix=uuid4().hex[:12]
    name='cloudpulse-phase2-'+suffix
    volume=name+'-data'
    config=name+'-config'
    created_config=False
    created_volume=False
    created_container=False
    try:
        docker('volume','create',volume);created_volume=True
        docker('volume','create',config);created_config=True
        docker('run','--rm','--network','none','--mount',f'type=volume,source={config},target=/config',
               '--entrypoint','python',image,'-c',
               'import secrets; from cloudpulse.credentials import write_private; '
               'write_private("/config/operator.json", {"token":secrets.token_urlsafe(32)})')
        docker('run','-d','--name',name,'--network','none','--read-only',
               '--tmpfs','/tmp:rw,noexec,nosuid,size=16m',
               '--mount',f'type=volume,source={volume},target=/data',
               '--mount',f'type=volume,source={config},target=/config,readonly',
               '-e','CLOUDPULSE_OPERATOR_TOKEN_FILE=/config/operator.json',image)
        created_container=True
        for mode in ('ingest','restart'):
            if mode=='restart':docker('restart',name)
            for attempt in range(40):
                try:
                    docker('exec',name,'python','-c',
                           'import urllib.request; urllib.request.urlopen("http://127.0.0.1:3000/healthz",timeout=1)')
                    break
                except subprocess.CalledProcessError:
                    time.sleep(.25)
            else:raise RuntimeError('Backend failed startup: '+docker('logs',name))
            print(docker('exec','-i',name,'python','-B','-',mode,input=CHECK))
        print('PASS: private credential volume, enrollment/authentication, non-root startup, image contents, validation, deduplication, restart persistence')
    finally:
        if created_container:docker('rm','-f',name)
        if created_volume:docker('volume','rm',volume)
        if created_config:docker('volume','rm',config)


if __name__=='__main__':main()
