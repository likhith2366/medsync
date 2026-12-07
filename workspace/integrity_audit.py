"""Read-only end-of-campaign relational and artifact integrity audit."""
import json, subprocess
from pathlib import Path
root=Path(__file__).parent
code='''
import json
from core.models import Run,Outbox,Case,Scan,Decision
from core.hdf import digest
from core.storage import materialize
from django.db.models import Count
errors=[];checked=0
for run in Run.objects.filter(state='ready').iterator(chunk_size=100):
    try:
        if digest(materialize(run.result_path))!=run.result_sha256:errors.append(str(run.id))
    except Exception as exc:errors.append(str(run.id)+':'+type(exc).__name__)
    checked+=1
duplicates=Outbox.objects.filter(kind='run.published').values('run_id').annotate(n=Count('id')).filter(n__gt=1).count()
duplicate_decisions=Decision.objects.values('run_id','revision').annotate(n=Count('id')).filter(n__gt=1).count()
print(json.dumps({'cases':Case.objects.count(),'scans':Scan.objects.count(),'runs':Run.objects.count(),
'ready_artifact_hashes_checked':checked,'bad_artifacts':errors,'duplicate_publications':duplicates,
'duplicate_decision_revisions':duplicate_decisions,'pending_runs':Run.objects.filter(state__in=['queued','running']).count(),
'failed_runs':list(Run.objects.filter(state='failed').values('id','error'))},default=str))
'''
results={}
for project in ('medsync','slideflow'):
    response=subprocess.run(['docker','compose','-f','compose.integration.yaml','exec','-T',project,'python','manage.py','shell','-c',code],cwd=root,capture_output=True,text=True,check=True)
    result=json.loads(response.stdout.strip().splitlines()[-1]);results[project]=result
    assert not result['bad_artifacts'] and not result['duplicate_publications'] and not result['duplicate_decision_revisions'],result
(root/'evidence/scale-integrity.json').write_text(json.dumps(results,indent=2))
print(json.dumps(results))
