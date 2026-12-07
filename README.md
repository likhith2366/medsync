# MedSync

Durable analysis orchestration, resumable transfers, and an operations console.

The source plan is preserved in `SPECIFICATION.docx`. Demo images are synthetic. The default independent CPU analyzer processes actual uploaded pixels into saturation/darkness heatmaps, threshold masks, component counts and a contrast index. It is deterministic image processing, not a trained diagnostic model.

## Open the independent local workspace

Open http://127.0.0.1:8001. Demo users are **reviewer**, **observer**, and **admin**, each with password **demo-review-2026**. Search for **SYN-0001** for a paired-slide example. The measured local workspace used 1,000 generated scale cases and 2,000 small historical HDF5 fixtures per project.

Use the standalone setup below after cloning this repository. Python 3.11+ is required; the viewer also needs Node.js/npm. Stop another application on the same port before starting.

The large scale dataset is generated locally, not stored in Git. After startup, use `python manage.py seed_scale --cases 1000 --runs 2000` to create additional test cases and small historical result fixtures.

## Implemented behavior

- Organization-scoped cases, reviewer/observer/admin permissions, expiring browser tokens and a separately rotated integration credential.
- Chunked resumable upload with checksums, idempotency, replay checks, quota reservations, and image validation (80 MiB / 20 million pixels).
- PostgreSQL durable jobs, 20-second leases and five-second heartbeats, attempt history, retry backoff, fencing, and authenticated HTTP analysis.
- Transactional outbox, Kafka-compatible Redpanda relay, deduplicating consumer, and signed result callbacks.
- Private S3-compatible objects with checksums, signed download links, and bounded HDF5 parser execution.
- Immutable algorithm snapshots and parameters, review revision conflicts, audit events, case notes and priority.
- Polygon, rectangle, freehand and point annotations; annotation editing, erasing, undo/redo and per-scan persistence in SlideFlow.
- Tiled OpenSeadragon viewing, heatmap/mask overlays, synchronized version comparison, and renewed image tickets.
- CSV, JSON, HDF5, PDF and annotated PNG exports; browser viewport PNG/JPEG capture in SlideFlow.
- Registry/team administration, queue/storage visibility, Prometheus metrics and a Grafana dashboard.
- Encrypted backup, verified restore, cleanup dry runs, tile warming and reproducible fixture/load generators.

By default both projects are independent: each API uses its own worker pool and pixel analyzer, database, bucket and data volume. They share local PostgreSQL/MinIO/Redpanda infrastructure but do not invoke one another. The optional cross-project client is disabled by default. Kafka events carry metadata only. Durable database workers also drain queued jobs, so broker availability does not determine job acceptance.

## Standalone development

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.lock.txt
./start.ps1
# Later:
./stop.ps1
```

This mode uses SQLite, local artifacts, Waitress and a separate HTTP analyzer. It does not start Kafka or S3. The independent `compose.yaml` provides PostgreSQL, API, worker and analyzer: `docker compose up --build -d`. For the viewer, build the frontend first with `npm ci` and `npm run build` in `frontend/`. This smaller Compose profile is configuration-validated; the parent integrated profile is the container runtime tested delivery.

## Validation

```powershell
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\python manage.py check
.\.venv\Scripts\python manage.py makemigrations --check --dry-run
```

SlideFlow also has `npm.cmd run build` and `npm.cmd run test:e2e` under `frontend`. Browser tests require both running applications and the seeded demo users; they create synthetic records.

See [measured scale results](docs/SCALE_RESULTS.md) and [validation summary](docs/VALIDATION.txt). The full raw campaign evidence remains in the local delivery workspace. See `docs/API.md` for contracts and `ROADMAP.md` for acceptance boundaries.

## Operations

Management commands include `worker`, `relay`, `consume`, `init_storage`, `init_broker`, `seed_workspace`, `seed_scale`, `generate_fixtures`, `build_tiles`, `fetch_transfer`, `backup`, `restore_backup`, and `cleanup`. Run `python manage.py <command> --help` for exact options. Stop writers before backups; preserve the separate Fernet `BACKUP_KEY` securely. Restore refuses populated destinations. Keep backups outside the data volume for disaster recovery.

Native logs are in `logs/`; Docker logs use `docker compose logs`. Root `.env` and `.local-secrets/` are private, ignored local configuration. Rotate the integration token in both services together. Demo credentials and loopback defaults are for local review.

## Local scale profile

The separately measured shared-host profile used eight API threads and two durable workers per application, plus a MedSync Kafka consumer. This repository ships the smaller independent Compose profile; its capacity is not claimed to equal that measured profile. HTTP analyzer body receipt times out after ten seconds; full-image decoding is serialized per analyzer, and tile/report image decoding is bounded per API process. Failed requests release temporary files.

`image-tissue-1.0` uses 1.6 Ã— saturation + 1.2 Ã— darkness, clipped to [0,1]; version 2 uses its square root. The configured threshold produces the mask. Regions are four-connected components in a 64 Ã— 48 grid. The contrast index is twice the luminance standard deviation expressed as a percentage. These labels are measurements, not confidence or disease predictions. Older synthetic algorithms and results remain immutable history.

The `evidence/recovery-campaign/benchmark-results.json` file records 30/30 forced worker-kill trials, median 20.85 seconds, maximum 21.17 seconds, no missing/duplicate publications. The former failed trial and its analyzer timeout fix are retained separately. The completed workload results and capacity boundaries are summarized in `docs/SCALE_RESULTS.md`.

## Local workspace layout

The shared local deployment and validation tools live in `medsync/workspace/` beside the viewer checkout (`SlideFlow` locally until Docker releases its folder, then `digital-pathology-viewer`). Run `./start-all.ps1 -Observability` from that workspace directory to launch both independent apps with monitoring. Run `./stop-all.ps1` there to stop them without deleting data. Each repository also retains its own standalone launchers.
