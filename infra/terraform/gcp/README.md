# `infra/terraform/gcp`

Not built yet. To run mymlflow on Google Cloud today, use the Helm chart (`infra/helm/pycaret`) on GKE with Cloud SQL (PostgreSQL), Memorystore (Redis) and a GCS bucket reached through its S3 interoperability endpoint, or the Docker installer (`infra/install`) on a Compute Engine VM.
The `modules/single-vm` module renders cloud-init user-data you can pass as `metadata.user-data` to a `google_compute_instance`.
