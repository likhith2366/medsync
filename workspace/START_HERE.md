# MedSync and SlideFlow â€” local delivery

Two separate project folders are built and independently runnable. Original Word documents remain unchanged and are copied as each project's SPECIFICATION.docx.

| Project | Running application | Instructions |
| --- | --- | --- |
| MedSync | http://127.0.0.1:8001 | [README](../README.md) |
| SlideFlow | http://127.0.0.1:8002 | [README](../../SlideFlow/README.md) |
| Monitoring | http://127.0.0.1:3000/d/pathology-lab | [Deployment notes](infra/README.md) |

Log in with **reviewer / demo-review-2026**. The **observer** and **admin** demo accounts use the same password. Search **SYN-0001** for a paired-slide example; Each project contains 1,000 generated scale cases and 2,000 small historical result fixtures. Test annotations and history are retained so the workflow is visible immediately.

## Review the workflow

1. Open SlideFlow, choose a slide, select an algorithm version and run analysis. Its own local CPU analyzer processes the source pixels and publishes a checksum-verified result.
2. Turn on heatmap/mask layers, draw/edit annotations, compare historical runs and accept/reject a result. Export CSV, JSON, HDF5, PDF or PNG.
3. Open MedSync to inspect queue state, upload/resume a source, dispatch jobs and review audit history.
4. Use SlideFlow's operations/team panel; sign in as admin for registry/team controls or observer for read-only review.

## Start and stop later

The default launcher uses eight API threads and two workers per project (`-Basic` selects the smaller profile). With Docker Desktop running, from A:\pathAi\medsync\workspace:

```powershell
# Already set up on this machine:
./start-all.ps1 -Observability
# Stop services, retaining all data:
./stop-all.ps1
```

On a fresh checkout run `./setup.ps1` first. It builds the frontend/images and generates local secrets. Initial MinIO compilation takes several minutes. Each project's native `start.ps1` is an independent SQLite/local-storage option; stop Docker first to avoid port conflicts. Native mode does not provide the integrated Kafka/S3 profile.

## Verification updated December 7, 2026

- 44 backend tests per project passed (88 total), covering service-token rotation, authorization, transfers, retries, callbacks, exports, checksums and conflicts. Final container results are in `evidence/final-acceptance/`.
- Four Chromium end-to-end scenarios passed across both apps: annotation tools/editing/undo/redo, review, comparison, export and roles. The first final-suite attempt exceeded a 30-second analysis wait; the unchanged full suite passed on rerun in 46.5 seconds. Both attempt logs are preserved. TypeScript and production build passed.
- Eight final live integration checks passed against PostgreSQL, MinIO and Redpanda, including independent pixel analysis, exports, review conflicts and worker stop/start recovery: [results](evidence/independent-integration-results.json). The original connected-analysis results are historical.
- Forced worker termination recovered one published result on the second attempt in 20–21 seconds across 30 repeated trials: [recovery](evidence/recovery-campaign/benchmark-results.json).
- Encrypted backup restored into an empty PostgreSQL database with matching 33 cases and 35 runs and checked artifact hashes: [restore](evidence/restore-results.json).
- Three 15-minute steady-load repeats per application processed **347,595 requests with zero errors**, with 25 simulated clients per application running simultaneously. All **943 accepted analysis jobs completed**. Median repeat p95 was **327.5 ms for MedSync** and **319.4 ms for SlideFlow**. See [current scale measurements](SCALE_RESULTS.md) and the raw files in `evidence/scale-campaign/`.
- Fifty source-pipeline trials passed: five repeats at each 2/8/20/50/80 MB size per application, checking transfer resume, source/result hashes and independent pixel analysis. Each application also accepted 10,000 duplicate submissions as exactly one job and resolved 100 competing review writes as one acceptance plus 99 conflicts.
- The completed steady, soak, burst and stress campaign recorded **573,316 requests**, **44 request failures**, and **all 1,661 accepted jobs completed**. Failures occurred at 150 clients per app. The 30-minute soak and three burst repeats had zero workload-request errors, but latency increased substantially: about 1.6–1.7 seconds p95 at 50 clients and 5 seconds at 100 clients. The 150-client profile exceeds this laptop's supported interactive capacity.
- Prometheus reports both API targets healthy. Grafana renders six live panels. Compose files pass configuration validation; Terraform passes validate; Kubernetes manifests parse successfully.
- The final integrity audit verified **6,327 ready artifact hashes** with no mismatches, duplicate publications, duplicate decision revisions or pending jobs. One failed record from the earlier pre-fix recovery trial is intentionally preserved.

These are local, co-located synthetic workload measurements. They do not establish production capacity or meet every original latency target. Queue submission latency is measured separately from analysis completion. The 30-second worker recovery target passes all 30 recorded trials. Full-resolution whole-slide compatibility and the complete document-specific hardware matrix remain outside the qualified local profile.

## Evidence and operations

- [SlideFlow desktop](evidence/slideflow-desktop.png), [mobile](evidence/slideflow-mobile.png), [MedSync](evidence/medsync-desktop.png), [monitoring](evidence/monitoring.png).
- [Five-minute recorded walkthrough](evidence/demo/five-minute-walkthrough.webm), [sample report](evidence/demo/review-report.pdf), and [measured scale results](SCALE_RESULTS.md).
- `integration_check.py`, `chaos_check.py`, `restore_check.py`: executable live checks. Recovery/restore temporarily stop workers; run when no one is reviewing.
- `load_suite.py`: repeatable mixed workload, raw per-request CSV, percentiles and resource samples. It supports longer runs and creates synthetic records.
- Application commands provide encrypted backup/restore, allowlisted remote fetching, fixtures, tile warming and cleanup dry runs.

At your request everything remains local and independent. AWS/Kubernetes files are optional references and have not been deployed. No cloud resources or remote Git repositories were created. The default analyzer measures actual image pixels; demo slides remain synthetic and there are no diagnostic predictions. Each project's ROADMAP.md and [infrastructure notes](infra/README.md) record precise production and benchmark boundaries.

The extended acceptance campaign is tracked in `evidence/scale-campaign/`. Only completed, uninterrupted runs enter the scale report. Interrupted soak logs are retained separately because Windows Modern Standby suspended execution. The runner requests temporary system/display wakefulness and detects sampling gaps; it does not change the machine's power plan. Historical five-minute results predate the independent pixel analyzer. File-size, replay, browser, steady, soak, burst and stress phases save separate raw evidence.

The workspace root contains only `medsync/` and `SlideFlow/`. The viewer repository is published as `digital-pathology-viewer`; its local rename is deferred while Docker holds the directory open. After closing Docker, run `medsync/workspace/rename-viewer.ps1`.
