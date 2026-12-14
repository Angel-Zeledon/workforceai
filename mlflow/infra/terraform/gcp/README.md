# `infra/terraform/gcp`

The Google Cloud modules live in `../modules/`:

- `../modules/gcp-gke` - production on GKE: VPC, private regional cluster with Workload Identity and an optional GPU pool, Cloud SQL PostgreSQL, Memorystore Redis, a Cloud Storage bucket, Secret Manager and the Helm chart (`infra/helm/pycaret`). Complete call: `../examples/gcp-gke-production`.
- `../modules/single-vm` - renders cloud-init user-data you can pass as `metadata.user-data` to a `google_compute_instance`.

Not built yet: a ready-made Compute Engine wrapper around `single-vm` (like `../modules/single-vm/aws`).
