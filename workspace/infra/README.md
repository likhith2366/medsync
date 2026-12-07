# Deployment reference

The tested local deployment is `../compose.integration.yaml`. The Kubernetes and AWS files are reference configurations, not a deployed or production-qualified environment.

## Kubernetes

`kubernetes/base.yaml` includes namespace, app configuration, API services/deployments, analyzer, durable workers, relays, network policy and shared artifact PVCs. Provision PostgreSQL (two databases), S3 buckets and a Kafka-compatible broker first. Set endpoints/buckets/topics to the actual services. Both application replicas and their worker must share a ReadWriteMany filesystem; configure a suitable storage class (for example EFS CSI). Default single-node disk classes do not meet that requirement.

Create an `app-secrets` Secret in the `pathology` namespace containing `SECRET_KEY`, `POSTGRES_PASSWORD`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `CALLBACK_SECRET`, `METRICS_TOKEN`, `ANALYZER_TOKEN`, `INTEGRATION_TOKEN` and `MEDSYNC_TOKEN`. The final two values must match and be 40 hexadecimal characters. Prefer workload identity instead of static S3 credentials on AWS. Replace local image tags with private registry image digests and configure pulls.

Before starting application traffic, run each image as a one-time initialization job with the same environment and volume: `python manage.py migrate && python manage.py init_storage && python manage.py init_broker && python manage.py seed_workspace`. This local seed creates demo accounts; replace seeding with controlled account provisioning for other deployments. Keep API replicas stopped until migrations complete. The persistent DB queue workers provide processing; Kafka relays provide lifecycle events. The local Compose additionally runs a MedSync Kafka consumer.

Add a TLS ingress and the real domain to `ALLOWED_HOSTS`. The network policy permits internal namespace traffic and ingress-nginx; adapt it to your controller. Configure backups, resource quotas, secrets rotation and alerts for the target platform. These manifests have been YAML-parsed, not cluster-tested.

## AWS Terraform

`terraform/main.tf` defines private EKS, encrypted PostgreSQL, KMS, private/versioned S3 and optional MSK, using an existing VPC and private subnets. `terraform init -backend=false` and `terraform validate` pass. No plan/apply was performed. Supply a currently supported EKS version, account-specific inputs and a protected remote state backend. The runner needs private cluster connectivity and private subnet egress/endpoints.

The template creates the `medsync` database; create `slideflow` separately. Provision per-project artifact buckets or adapt the application bucket configuration with deliberate namespace isolation. Add EFS/CSI, registry, ingress, DNS/certificates, workload identity and secret distribution. Optional MSK uses TLS and requires the Kafka client deployment to be configured for TLS (the local default is plaintext). The template is a starting point, not a turnkey cloud release.

## Optional local TLS

`docker compose -f compose.integration.yaml -f compose.tls.yaml up -d` adds Caddy on port 8443 for `medsync.localhost` and `slideflow.localhost`. Its local CA must be trusted by the browser before normal HTTPS use. The default HTTP loopback profile remains the tested review URL; no public DNS or certificate was created.

## Storage and retention

Artifacts use immutable keys and SHA-256 verification. S3 versioning is enabled. AWS bucket initialization configures incomplete-upload cleanup; the bundled MinIO endpoint does not implement that lifecycle API. Administer object versions and incomplete uploads separately there. `cleanup` defaults to a dry run over unreferenced local files. Encrypted backups must be copied outside the Docker volume and their keys retained separately.
