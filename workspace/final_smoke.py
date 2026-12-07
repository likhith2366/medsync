"""Read-only checks for the running review workspace; never logs credentials/URLs."""
import hashlib
import json
from pathlib import Path
import requests

checks = []
for name, port in (("MedSync",8001),("SlideFlow",8002)):
    base=f"http://127.0.0.1:{port}"
    s=requests.Session()
    response=s.post(base+'/api/v1/login',json={'username':'reviewer','password':'demo-review-2026'},timeout=15)
    response.raise_for_status()
    s.headers['Authorization']='Token '+response.json()['token']
    health=s.get(base+'/healthz',timeout=15);health.raise_for_status()
    cases=s.get(base+'/api/v1/cases?search=SYN-0001',timeout=15);cases.raise_for_status()
    runs=s.get(base+'/api/v1/analysis-runs',timeout=15);runs.raise_for_status()
    rows=runs.json()
    if isinstance(rows,dict):rows=rows['results']
    ready=next(r for r in rows if r['state']=='ready')
    signed=s.get(base+f"/api/v1/artifacts/{ready['id']}/download",timeout=15);signed.raise_for_status()
    signed=signed.json()
    assert not signed['requires_token']
    result=requests.get(signed['url'],timeout=30);result.raise_for_status()
    direct=s.get(base+f"/api/v1/analysis-runs/{ready['id']}/export/h5",timeout=30);direct.raise_for_status()
    assert hashlib.sha256(result.content).digest()==hashlib.sha256(direct.content).digest()
    checks.append({'project':name,'health':health.status_code,'case_lookup':cases.status_code,'private_signed_download_matches':True,'bytes':len(result.content)})
targets=requests.get('http://127.0.0.1:9090/api/v1/targets',timeout=15).json()['data']['activeTargets']
assert len(targets)==2 and all(t['health']=='up' for t in targets)
checks.append({'monitoring_targets_healthy':2})
Path('evidence/final-smoke.json').write_text(json.dumps(checks,indent=2))
print(json.dumps(checks))
