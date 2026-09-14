# Implementation and acceptance status

The local integrated application is implemented and exercised. Original planning targets are preserved in `SPECIFICATION.docx`; they are not all claimed as measured acceptance results.

| Area | Delivery | Evidence / boundary |
| --- | --- | --- |
| Separate applications | Independent repositories, APIs, data stores and launchers | Integrated Docker stack running |
| Transfers | Chunk resume, duplicate replay, checksum, quota; allowlisted remote Range command | Automated API and live integration checks; remote Range recovery is not load-qualified |
| Orchestration | Durable jobs, retries, leases, isolated HDF parsing, signed callbacks | Backend tests; forced worker termination recovered in 20–21 seconds across 30 trials |
| Messaging/storage | Real Redpanda and MinIO with private objects | Live relay/inbox/object checks; publication is fenced, event delivery is at least once |
| Viewer/review | Overlays, comparison, annotation tools, editing, roles and exports | Four Chromium end-to-end scenarios and backend tests |
| Backup | Encrypted metadata/artifact archive and checked restore | Fresh PostgreSQL restore matched 33 cases and 35 runs |
| Monitoring | Metrics, Prometheus, Grafana and resource snapshots | Local running services |
| Scale | 1,000 generated cases, completed steady/soak/burst/stress campaign | 573,316 requests across both apps, 44 request failures at 150 clients/app; all 1,661 accepted jobs completed. See docs/SCALE_RESULTS.md for measured limits |
| Infrastructure | Docker runtime; Kubernetes and Terraform reference files | Terraform validate and Compose config checks; no Kubernetes/AWS runtime deployment |

## Remaining production acceptance work

- Execute the full document-specific concurrency, long-soak, storage-volume and browser frame-rate matrix on dedicated target hardware. Current measurements do not establish production capacity or all latency targets.
- The independent local image analyzer now measures actual pixels and outputs canonical schema v1. A trained diagnostic model and schema-v2 compatibility remain outside the delivered image-feature method.
- Cloud deployment was removed from the requested scope: both projects remain local. Infrastructure files are optional references.
- Add deployment-specific identity federation, secrets rotation, centralized audit retention, disaster-recovery scheduling and external penetration testing before multi-user internet exposure.
- Validate full-resolution whole-slide formats beyond the bounded PNG/JPEG/TIFF image contract. The displayed scale is pixels, not a calibrated physical length.
- Qualify distributed storage admission at greater scale. Current quota accounts for local materialized files and transfer reservations; it is not a global S3 version-retention budget. MinIO object versions require separate retention administration.

The current 20-second lease with five-second heartbeat passed 30 repeated SIGKILL recovery trials; maximum observed recovery was 21.17 seconds. There are no clinical accuracy or regulatory claims.
