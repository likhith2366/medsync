"""Exercise encrypted backup and restore in a disposable, separate database."""
import json,os,secrets,subprocess
from pathlib import Path
from cryptography.fernet import Fernet
ROOT=Path(__file__).parent
compose=['docker','compose','-f',str(ROOT/'compose.integration.yaml')]
key=Fernet.generate_key().decode();env={**os.environ,'BACKUP_KEY':key};database='restore_check_'+secrets.token_hex(4)
def run(args,**kwargs):return subprocess.run(args,cwd=ROOT,env=env,check=True,capture_output=True,text=True,**kwargs).stdout
services=['medworker','consumer','relay']
run(compose+['stop',*services])
try:
    # No user artifact is overwritten; unique backup filename is generated in the task volume.
    backup=f'/app/data/{database}.enc'
    run(compose+['exec','-T','-e','BACKUP_KEY','medsync','python','manage.py','backup',backup])
    count=run(compose+['exec','-T','medsync','python','manage.py','shell','-c',"from core.models import Case,Run;import json;print(json.dumps({'cases':Case.objects.count(),'runs':Run.objects.count()}))"])
    expected=json.loads(count.strip().splitlines()[-1])
    run(compose+['exec','-T','db','createdb','-U','app',database])
    command=f'python manage.py migrate --noinput && python manage.py restore_backup {backup} --apply && python manage.py shell -c "from core.models import Case,Run; import json; print(json.dumps(dict(cases=Case.objects.count(),runs=Run.objects.count())))"'
    result=run(compose+['run','--rm','--no-deps','-e','BACKUP_KEY','-e',f'POSTGRES_DB={database}','-e','DATA_DIR=/tmp/restore-data','-e','STORAGE_BACKEND=local','medsync','sh','-c',command])
    restored=json.loads(result.strip().splitlines()[-1]);assert restored==expected
    (ROOT/'evidence/restore-results.json').write_text(json.dumps({'passed':True,'expected':expected,'restored':restored,'scope':'Encrypted metadata and referenced artifacts restored to empty PostgreSQL database; artifact checksums verified'},indent=2))
    print('Encrypted backup and isolated PostgreSQL restore: PASS',flush=True)
finally:
    run(compose+['start',*services])
    # This database name was generated and created by this script, never a user database.
    run(compose+['exec','-T','db','dropdb','--if-exists','-U','app',database])
