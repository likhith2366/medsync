# API contract

Base `/api/v1`; login returns a token. Send `Authorization: Token <token>`. Browser tokens expire after 12 hours. Image tickets expire after an hour and can be renewed. UUID path parameters are scoped to the authenticated user's ownership or organization.

| Method and path | Contract |
| --- | --- |
| POST `/login`, `/logout` | Username/password login; revoke session |
| GET `/cases` | Search, page, priority/state filters and validated ordering; 50/page |
| PATCH `/cases/{id}` | Notes and priority; reviewer/admin only |
| GET `/algorithms` | Active versions and parameter schemas |
| GET/PATCH `/registry` | Staff-managed algorithm registry |
| GET/POST `/team` | Organization memberships and role changes |
| POST `/transfers` | Multipart file, case_alias, sha256; simple transfer |
| GET/POST `/resumable-transfers` | List/create resumable transfer; required Idempotency-Key |
| GET/POST/DELETE `/resumable-transfers/{id}` | Status, finalize, cancel |
| PUT `/resumable-transfers/{id}/chunks` | Raw bytes, Upload-Offset header; bounded chunk; offset returned |
| GET/POST `/analysis-runs` | List/filter or submit scan_id, algorithm_id, parameters; required Idempotency-Key |
| GET `/analysis-runs/{id}` | State, stages, attempts, provenance, metrics and review |
| POST `/analysis-runs/{id}/retry` | Create a new run for a failed job |
| POST `/analysis-runs/{id}/review` | decision, reason, revision; reject requires reason |
| GET `/analysis-runs/{id}/export/{format}` | csv, json, h5, pdf, png |
| GET `/analysis-runs/{id}/layers/{kind}` | heatmap/mask overlay |
| GET `/artifacts/{id}/download` | Private artifact URL and expiry; local fallback requires token |
| POST `/result-callbacks` | Timestamped HMAC signature, event deduplication, attempt/checksum verification |
| GET/POST `/scans/{id}/annotations` | Normalized geometry; update uses id and current version |
| DELETE `/annotations/{id}` | Current version in JSON body |
| GET `/scans/{id}/ticket` | Renew scan-scoped image capability |
| GET `/scans/{id}/tiles/{z}/{x}/{y}` | Signed tile access |
| GET `/operations`, `/activity` | Scoped queue/storage summary and audit history |

`/healthz` is a readiness endpoint; `/metrics` requires `Authorization: Bearer <METRICS_TOKEN>`. Validation errors use 400, authentication 401, permission 403, stale revisions or conflicting replay 409, quota refusal 507. API tests contain executable request examples; serializers/views are the authoritative field contract. Review/annotation writes use optimistic versions; retry creates new provenance rather than mutating old results.

