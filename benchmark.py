"""Small authenticated metadata baseline; never a capacity claim."""
import argparse,csv,json,os,platform,time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from pathlib import Path
import requests

parser=argparse.ArgumentParser()
parser.add_argument('--url',default='http://127.0.0.1:8001')
parser.add_argument('--samples',type=int,default=100)
parser.add_argument('--clients',type=int,default=5)
parser.add_argument('--output',default='benchmarks/latest')
args=parser.parse_args()
if not 1<=args.samples<=100000 or not 1<=args.clients<=100:parser.error('Use 1–100000 samples and 1–100 clients')
login=requests.post(args.url+'/api/v1/login',json={'username':os.environ.get('BENCH_USER','reviewer'),'password':os.environ.get('DEMO_PASSWORD','demo-review-2026')},timeout=10)
login.raise_for_status();headers={'Authorization':'Token '+login.json()['token']}
for _ in range(5):requests.get(args.url+'/api/v1/cases',headers=headers,timeout=10).raise_for_status()
def sample(index):
    start=time.perf_counter()
    try:
        r=requests.get(args.url+'/api/v1/cases',headers=headers,timeout=15)
        code=r.status_code
    except requests.RequestException:code=0
    return {'sample':index,'latency_ms':round((time.perf_counter()-start)*1000,3),'status':code}
start=time.perf_counter()
with ThreadPoolExecutor(max_workers=args.clients) as pool:rows=list(pool.map(sample,range(args.samples)))
duration=time.perf_counter()-start
success=sorted(r['latency_ms'] for r in rows if r['status']==200)
def percentile(p):return success[min(len(success)-1,int((len(success)-1)*p))] if success else None
out=Path(args.output);out.mkdir(parents=True,exist_ok=True)
with (out/'requests.csv').open('w',newline='') as file:
    writer=csv.DictWriter(file,fieldnames=['sample','latency_ms','status']);writer.writeheader();writer.writerows(rows)
report={'timestamp':datetime.now(timezone.utc).isoformat(),'scope':'Short local metadata baseline, not sustained capacity or clinical inference','url':args.url,'endpoint':'GET /api/v1/cases','samples':args.samples,'clients':args.clients,'warmup_requests':5,'successes':len(success),'errors':len(rows)-len(success),'elapsed_seconds':duration,'successful_requests_per_second':len(success)/duration,'p50_ms':percentile(.5),'p95_ms':percentile(.95),'p99_ms':percentile(.99),'environment':{'platform':platform.platform(),'python':platform.python_version(),'processor':platform.processor(),'logical_cpus':os.cpu_count(),'database':'SQLite unless POSTGRES_HOST configured','server':'Django development server','load_generator_colocated':True}}
(out/'results.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
if report['errors']:raise SystemExit(1)
