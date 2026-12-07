"""Controlled crash test against this workspace's Compose project only."""
import json,subprocess,time,uuid
from pathlib import Path
import requests
ROOT=Path(__file__).parent
def docker(*args):return subprocess.run(['docker','compose','-f',str(ROOT/'compose.integration.yaml'),*args],cwd=ROOT,check=True,capture_output=True,text=True).stdout
s=requests.Session();base='http://127.0.0.1:8001/api/v1'
r=s.post(base+'/login',json={'username':'reviewer','password':'demo-review-2026'},timeout=10);r.raise_for_status();s.headers['Authorization']='Token '+r.json()['token']
scan=s.get(base+'/cases?search=SYN-0001',timeout=10).json()['results'][0]['scans'][0];algorithm=s.get(base+'/algorithms',timeout=10).json()[0]
docker('stop','consumer');docker('pause','analyzer');run=None
try:
    response=s.post(base+'/analysis-runs',json={'scan_id':scan['id'],'algorithm_id':algorithm['id']},headers={'Idempotency-Key':str(uuid.uuid4())},timeout=10);response.raise_for_status();run=response.json()
    deadline=time.monotonic()+20
    while time.monotonic()<deadline:
        state=s.get(base+'/analysis-runs/'+run['id'],timeout=10).json()
        if state['state']=='running':break
        time.sleep(.2)
    assert state['state']=='running'
    docker('kill','-s','SIGKILL','medworker');started=time.monotonic();print('Killed worker during active analysis; checking lease recovery.',flush=True)
finally:
    docker('unpause','analyzer');docker('start','medworker')
try:
    deadline=time.monotonic()+100
    while time.monotonic()<deadline:
        state=s.get(base+'/analysis-runs/'+run['id'],timeout=10).json()
        if state['state']=='ready':break
        if state['state']=='failed':raise AssertionError(state['error'])
        time.sleep(1)
    assert state['state']=='ready';assert state['attempt']>=2
    elapsed=time.monotonic()-started
    check="from core.models import Run,Outbox; import json; r=Run.objects.get(id='"+run['id']+"'); print(json.dumps({'published':Outbox.objects.filter(run=r,kind='run.published').count(),'attempts':r.attempt,'state':r.state}))"
    result=json.loads(docker('exec','-T','medsync','python','manage.py','shell','-c',check).strip().splitlines()[-1]);assert result['published']==1
    result.update(run_id=run['id'],recovery_seconds=elapsed,scenario='SIGKILL during paused HTTP analyzer; recovered after lease expiry')
    (ROOT/'evidence/chaos-results.json').write_text(json.dumps(result,indent=2));print(json.dumps(result),flush=True)
finally:docker('start','consumer')
