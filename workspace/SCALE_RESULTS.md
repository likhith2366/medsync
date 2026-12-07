# Local scale measurements

Independent applications on a shared Intel i5-11300H / 16 GB host; Docker has eight logical CPUs and approximately 8 GB RAM. The load generator shares the machine. Eight API threads and two durable workers per application; MedSync also has a Kafka consumer. PostgreSQL, MinIO and a single-node Redpanda broker (one existing MedSync topic partition, three SlideFlow topic partitions) are shared infrastructure. Pixel-feature analysis is deterministic and non-diagnostic.

Each dataset starts with 1,000 generated cases, paired source scans and 2,000 small HDF5 history fixtures. Source-transfer tests use real 2/8/20/50/80 MB files; history result files are small canonical grids, not 2–16 MB HDF5 fixtures. These are distinct measurement boundaries.

| Scenario | Clients/app | Measured seconds/repeat | Repeats | Requests | Errors | Median p95 (ms) | p95 range (ms) | Median successful req/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| medsync-burst | 100 | 300 | 3 | 28612 | 0 | 5388.4 | 5154.0–6309.3 | 31.60 |
| medsync-soak | 50 | 1800 | 1 | 78366 | 0 | 1692.5 | 1692.5–1692.5 | 43.54 |
| medsync-steady | 25 | 900 | 3 | 172994 | 0 | 327.5 | 311.6–332.2 | 64.62 |
| medsync-stress | 150 | 60 | 3 | 5101 | 30 | 20286.6 | 14908.0–20307.3 | 25.05 |
| slideflow-burst | 100 | 300 | 3 | 29090 | 0 | 5080.5 | 5033.7–6385.4 | 31.84 |
| slideflow-soak | 50 | 1800 | 1 | 79346 | 0 | 1635.5 | 1635.5–1635.5 | 44.08 |
| slideflow-steady | 25 | 900 | 3 | 174601 | 0 | 319.4 | 309.7–325.8 | 65.21 |
| slideflow-stress | 150 | 60 | 3 | 5206 | 14 | 19454.0 | 14071.1–24299.4 | 26.17 |

Only completed, uninterrupted files are listed. API latency excludes queue completion; accepted job reconciliation is in each result JSON. Browser paint timings and source transfer rates are separate evidence. Warmup is excluded from measured request rows. Steady/soak phases use three-minute warmup; burst/stress phases use one minute. Soak is one sustained 30-minute run, not three soak repeats. Accepted-job totals include warmup jobs, so they differ from measured enqueue-request counts.

The 25-client profile is the best measured interactive operating point: about 65 successful requests/second per application, with median repeat p95 around 0.32 seconds. At 50 clients, p95 rises to 1.6–1.7 seconds; at 100 clients, to about 5 seconds. The 150-client stress profile is beyond supported interactive capacity: 44 transport/request failures were recorded, with median repeat p95 around 19–20 seconds. The runner groups request exceptions as status 0, so the raw files do not identify every exception subtype. Monitoring sample requests also timed out during burst/stress; these are recorded separately in progress logs and excluded from workload request totals. The API containers had zero restarts and no OOM termination after the campaign.

Across all eight scenarios: 573,316 measured requests, 44 request failures, and all 1,661 accepted analysis jobs ready with no failed or unresolved accepted jobs. The post-campaign audit verified 6,320 ready artifact hashes with no bad artifacts, duplicate publications, duplicate decision revisions or pending jobs. One earlier pre-fix failed recovery-test record is intentionally preserved.

Recovery: 30/30 trials passed, median 20.85 seconds, maximum 21.17 seconds, one terminal publication per run. The pre-fix failed trial is retained; interrupted analyzer uploads now time out after ten seconds.

Source transfer and analysis: see artifacts-8001/ and artifacts-8002/. Each has five repeats for every size, successful checkpoint resumption, original/result SHA-256 verification and measured per-stage timings. Duplicate replay and review contention: see replay-8001/ and replay-8002/.

Some earlier raw JSON files retain the old runner scope label "Synthetic inference". Those campaign runs used generated source fixtures with the configured independent pixel-feature analyzers; the scope label was corrected in the runner without changing request measurements.

This report does not establish cloud throughput, diagnostic accuracy, full-resolution whole-slide compatibility or the unexecuted Kafka partition/worker-count sweep. No AWS service is involved.
