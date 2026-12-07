import json
from pathlib import Path
root=Path(__file__).parent
values=dict(line.split('=',1) for line in (root/'.env').read_text().splitlines() if '=' in line)
(root/'.local-secrets/metrics.token').write_text(values['METRICS_TOKEN'])
panels=[]
for index,(title,expr,unit) in enumerate([
 ('Request rate','sum by (job) (rate(app_http_requests_total[1m]))','reqps'),
 ('API p95','histogram_quantile(0.95, sum by (le,job) (rate(app_http_seconds_bucket[5m])))','s'),
 ('Run states','app_runs','short'),
 ('Outbox pending','app_outbox_pending','short'),
 ('Artifact disk usage','app_storage_bytes','bytes'),
 ('Live workers','app_workers_alive','short')]):
 panels.append({'id':index+1,'type':'timeseries','title':title,'gridPos':{'x':(index%2)*12,'y':(index//2)*8,'w':12,'h':8},'datasource':{'type':'prometheus','uid':'prometheus'},'targets':[{'expr':expr,'refId':'A','legendFormat':'{{job}} {{state}}'}],'fieldConfig':{'defaults':{'unit':unit}}})
(root/'infra/grafana/lab.json').write_text(json.dumps({'title':'MedSync & SlideFlow · Local evidence','uid':'pathology-lab','schemaVersion':41,'version':1,'refresh':'10s','time':{'from':'now-30m','to':'now'},'panels':panels},indent=2))
print('Metrics token file and Grafana dashboard generated.')
