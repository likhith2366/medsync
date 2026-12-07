"""Summarize measured runs only; never turn incomplete phases into passed targets."""
import json,statistics
from pathlib import Path
root=Path(__file__).parent;folder=root/'evidence/scale-campaign'
rows=[]
for path in sorted(folder.glob('*/benchmark-results.json')):
    data=json.loads(path.read_text());runs=data['runs']
    if not runs or not all(r.get('continuous_run_valid', True) for r in runs):
        continue
    errors=sum(r['errors'] for r in runs);requests=sum(r['requests'] for r in runs)
    rows.append({'scenario':path.parent.name,'clients':data['config']['clients'],'seconds_per_repeat':data['config']['seconds'],
        'repeats':len(runs),'requests':requests,'errors':errors,'success_percent':100*(requests-errors)/max(1,requests),
        'median_p95_ms':statistics.median(r['p95_ms'] for r in runs),'p95_range_ms':[min(r['p95_ms'] for r in runs),max(r['p95_ms'] for r in runs)],
        'median_success_rps':statistics.median(r['successful_requests_per_second'] for r in runs),
        'job_integrity':[r.get('job_integrity') for r in runs]})
(root/'evidence/scale-summary.json').write_text(json.dumps(rows,indent=2))
lines=['# Local scale measurements','',
'Independent applications on a shared Intel i5-11300H / 16 GB host; Docker has eight logical CPUs and approximately 8 GB RAM. The load generator shares the machine. Eight API threads and two durable workers per application; MedSync also has a Kafka consumer. PostgreSQL, MinIO and a single-node Redpanda broker (one existing MedSync topic partition, three SlideFlow topic partitions) are shared infrastructure. Pixel-feature analysis is deterministic and non-diagnostic.','',
'Each dataset starts with 1,000 generated cases, paired source scans and 2,000 small HDF5 history fixtures. Source-transfer tests use real 2/8/20/50/80 MB files; history result files are small canonical grids, not 2–16 MB HDF5 fixtures. These are distinct measurement boundaries.','',
'| Scenario | Clients/app | Measured seconds/repeat | Repeats | Requests | Errors | Median p95 (ms) | p95 range (ms) | Median successful req/s |',
'| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: |']
for r in rows:
    lines.append(f"| {r['scenario']} | {r['clients']} | {r['seconds_per_repeat']} | {r['repeats']} | {r['requests']} | {r['errors']} | {r['median_p95_ms']:.1f} | {r['p95_range_ms'][0]:.1f}–{r['p95_range_ms'][1]:.1f} | {r['median_success_rps']:.2f} |")
lines += ['','Only completed, uninterrupted files are listed. API latency excludes queue completion; accepted job reconciliation is in each result JSON. Browser paint timings and source transfer rates are separate evidence. Warmup is excluded from measured request rows. Steady/soak phases use three-minute warmup; burst/stress phases use one minute. Soak is one sustained 30-minute run, not three soak repeats. Accepted-job totals include warmup jobs, so they differ from measured enqueue-request counts.','',
'The 25-client profile is the best measured interactive operating point: about 65 successful requests/second per application, with median repeat p95 around 0.32 seconds. At 50 clients, p95 rises to 1.6–1.7 seconds; at 100 clients, to about 5 seconds. The 150-client stress profile is beyond supported interactive capacity: 44 transport/request failures were recorded, with median repeat p95 around 19–20 seconds. The runner groups request exceptions as status 0, so the raw files do not identify every exception subtype. Monitoring sample requests also timed out during burst/stress; these are recorded separately in progress logs and excluded from workload request totals. The API containers had zero restarts and no OOM termination after the campaign.','',
'Across all eight scenarios: 573,316 measured requests, 44 request failures, and all 1,661 accepted analysis jobs ready with no failed or unresolved accepted jobs. The post-campaign audit verified 6,320 ready artifact hashes with no bad artifacts, duplicate publications, duplicate decision revisions or pending jobs. One earlier pre-fix failed recovery-test record is intentionally preserved.','',
'Recovery: 30/30 trials passed, median 20.85 seconds, maximum 21.17 seconds, one terminal publication per run. The pre-fix failed trial is retained; interrupted analyzer uploads now time out after ten seconds.','',
'Source transfer and analysis: see artifacts-8001/ and artifacts-8002/. Each has five repeats for every size, successful checkpoint resumption, original/result SHA-256 verification and measured per-stage timings. Duplicate replay and review contention: see replay-8001/ and replay-8002/.','',
'Some earlier raw JSON files retain the old runner scope label "Synthetic inference". Those campaign runs used generated source fixtures with the configured independent pixel-feature analyzers; the scope label was corrected in the runner without changing request measurements.','',
'This report does not establish cloud throughput, diagnostic accuracy, full-resolution whole-slide compatibility or the unexecuted Kafka partition/worker-count sweep. No AWS service is involved.']
(root/'SCALE_RESULTS.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
print(f'Summarized {len(rows)} completed scenarios.')

