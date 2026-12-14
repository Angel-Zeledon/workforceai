# Module `gcp-gke`

Production mymlflow on Google Cloud from zero: network, Kubernetes, managed database, cache, object storage, workload identity, secrets and the Helm chart. It mirrors `../aws-eks`.
Works with Terraform >= 1.5 and OpenTofu >= 1.6. All resources are plain `google_*` resources; no community modules. Validated with the `hashicorp/google` provider 6.x and 7.x.

## What it creates

| Area | Resources |
|------|-----------|
| APIs | Enables compute, container, sqladmin, servicenetworking, redis, secretmanager, cloudkms, iam (`enable_apis`) |
| Network | VPC, one regional node subnet with secondary ranges `pods` and `services`, Private Google Access, Cloud Router + Cloud NAT, private services access range and peering (Cloud SQL, Memorystore) |
| Kubernetes | Regional GKE cluster: private nodes, authorized networks on the API endpoint, Workload Identity, Dataplane V2 (enforces NetworkPolicy), secrets encrypted with Cloud KMS, release channel. CPU node pool with autoscaling; optional GPU node pool (taint `nvidia.com/gpu=present:NoSchedule`, label `mymlflow.io/pool=gpu`, driver installed by GKE). Dedicated least-privilege node service account |
| Database | Cloud SQL PostgreSQL: private IP only, TLS required, regional HA option, daily backups + point-in-time recovery, deletion protection, generated password |
| Cache | Memorystore Redis: private services access, AUTH, TLS (see below), STANDARD_HA option |
| Storage | Cloud Storage bucket: uniform access, public access prevention, versioning, abort incomplete uploads, optional version expiry |
| Access | App service account with `storage.objectAdmin` + `legacyBucketReader` on the one bucket, bound to the app Kubernetes service account (Workload Identity), plus an HMAC key (see below) |
| Secrets | Secret Manager: `<name>-app` (`jwt-secret`, `secrets-key`), `<name>-database`, `<name>-redis`, `<name>-storage` |
| Chart | Optional `helm_release` of `infra/helm/pycaret` and ingress-nginx |

## Differences from the AWS module

- **Object storage uses an HMAC key.** The app reaches object storage through the S3 API. Cloud Storage serves that API (`https://storage.googleapis.com`) only with HMAC keys, not with Workload Identity tokens. The module creates an HMAC key for the app service account and passes it to the chart as the Secret `<release>-s3` (`externalS3.existingSecret`). Workload Identity is bound anyway (annotation `iam.gke.io/gcp-service-account`) for Google client libraries. It also sets `AWS_REQUEST_CHECKSUM_CALCULATION` / `AWS_RESPONSE_CHECKSUM_VALIDATION` to `when_required` in `api.env`, because recent S3 clients send checksum headers Cloud Storage rejects.
- **Redis TLS is not verified.** Memorystore signs its TLS certificate with a per-instance CA the chart cannot mount, so the Redis URL carries `ssl_cert_reqs=none`: traffic is encrypted and stays inside the VPC, but the server certificate is not checked. Set `redis_transit_encryption = false` for plain AUTH-only connections.
- **GPU drivers and device plugin** are managed by GKE (no NVIDIA chart is installed).
- **metrics-server** ships with GKE, so the API and worker autoscalers work without an add-on.
- Network access to Cloud SQL and Memorystore is limited to the VPC (private IPs, no public endpoint), not to a node security group as on AWS.

## Usage

```hcl
module "mymlflow" {
  source = "../../modules/gcp-gke"

  project_id              = "my-project"
  region                  = "europe-west1"
  domain                  = "mlflow.example.com"
  master_authorized_cidrs = ["203.0.113.10/32"]
  image_tag               = "1.0.0"
}
```

The caller configures the `google`, `kubernetes` and `helm` providers. See `../../examples/gcp-gke-production`.
A brand-new cluster does not exist yet when providers are configured, so do the first apply in two steps:

```bash
terraform apply -var install_chart=false -var install_ingress_nginx=false
terraform apply
```

After the second apply, `kubectl -n ingress-nginx get svc` shows the load balancer IP. Create a DNS A record from your domain to it. HTTPS needs cert-manager and a cluster issuer in the cluster; the module does not install it.

## Inputs

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `project_id` | string | required | Google Cloud project |
| `region` | string | required | Region of every resource |
| `name` | string | `mymlflow` | Name prefix (max 20 characters) |
| `labels` | map(string) | `{}` | Extra labels |
| `domain` | string | required | Public host name of the app |
| `enable_apis` | bool | `true` | Enable the needed Google Cloud APIs |
| `subnet_cidr` / `pods_cidr` / `services_cidr` | string | `10.40.0.0/20` / `10.48.0.0/14` / `10.52.0.0/20` | Node subnet and secondary ranges |
| `master_ipv4_cidr_block` | string | `172.16.0.0/28` | Control plane private range |
| `private_service_access_prefix_length` | number | `16` | Range reserved for Cloud SQL / Memorystore |
| `release_channel` | string | `REGULAR` | GKE release channel |
| `kubernetes_version` | string | `""` | Minimum control plane version (empty = channel default) |
| `cluster_endpoint_public_access` | bool | `true` | Public Kubernetes API endpoint |
| `master_authorized_cidrs` | list(string) | `["0.0.0.0/0"]` | Who can reach the API endpoint. Restrict it |
| `cluster_admin_members` | list(string) | `[]` | Extra `roles/container.admin` members |
| `cluster_deletion_protection` | bool | `true` | Block cluster deletion |
| `gke_secrets_encryption` | bool | `true` | Encrypt Kubernetes secrets with Cloud KMS |
| `cpu_machine_type` | string | `e2-standard-4` | CPU node type |
| `cpu_node_count_per_zone` / `cpu_node_min_total` / `cpu_node_max_total` | number | `1` / `3` / `6` | CPU pool size |
| `node_disk_size_gb` | number | `100` | Node boot disk |
| `enable_gpu_node_pool` | bool | `false` | Create the GPU node pool |
| `gpu_machine_type` / `gpu_accelerator_type` / `gpu_accelerator_count` | | `g2-standard-8` / `nvidia-l4` / `1` | GPU node shape |
| `gpu_node_locations` | list(string) | `[]` | GPU zones (empty = cluster zones) |
| `gpu_node_min_total` / `gpu_node_max_total` | number | `0` / `2` | GPU pool size |
| `db_version` | string | `16` | PostgreSQL major version |
| `db_tier` | string | `db-custom-2-7680` | Cloud SQL tier |
| `db_disk_size_gb` / `db_disk_autoresize_limit_gb` | number | `100` / `500` | Disk and growth limit |
| `db_high_availability` | bool | `true` | Regional HA instance |
| `db_backup_retention_count` | number | `14` | Daily backups kept |
| `db_deletion_protection` | bool | `true` | Block deletion |
| `db_name` / `db_username` | string | `mlflow` | Database and user name |
| `redis_tier` | string | `STANDARD_HA` | Memorystore tier |
| `redis_memory_size_gb` | number | `2` | Memorystore capacity |
| `redis_version` | string | `REDIS_7_2` | Redis version |
| `redis_transit_encryption` | bool | `true` | TLS to Redis (unverified, see above) |
| `bucket_name` | string | `""` | Bucket name (empty = generated) |
| `bucket_force_destroy` | bool | `false` | Delete the bucket with its objects on destroy |
| `bucket_noncurrent_version_expiration_days` | number | `0` | Expire old versions (0 = never) |
| `install_ingress_nginx` | bool | `true` | Install ingress-nginx |
| `install_chart` | bool | `true` | Install the mymlflow chart |
| `chart_path` | string | `""` | Chart directory (empty = this repository's chart) |
| `namespace` / `release_name` / `service_account_name` | string | `mlflow` | Kubernetes names |
| `image_tag` | string | `""` | Release tag (`global.imageTag`) |
| `api_image_repository` / `web_image_repository` | string | `""` | Image repositories (private registry) |
| `gpu_worker_enabled` | bool | `false` | Enable the chart GPU worker (needs the GPU pool) |
| `scheduler_enabled` | bool | `true` | Dedicated scheduler Deployment (`PYCARET_SCHEDULER_ENABLED=false` on API pods) |
| `migrations_enabled` | bool | `true` | Migration hook Job |
| `api_autoscaling_enabled` / `api_min_replicas` / `api_max_replicas` | | `true` / `2` / `6` | API autoscaler |
| `worker_autoscaling_enabled` / `worker_min_replicas` / `worker_max_replicas` | | `true` / `2` / `10` | Worker autoscaler |
| `extra_helm_values` | any | `{}` | Extra Helm values, deep-merged by Helm |

## Outputs

| Name | Description |
|------|-------------|
| `cluster_name`, `cluster_location`, `cluster_endpoint`, `cluster_ca_certificate` | Cluster details for provider setup |
| `workload_identity_pool` | Workload Identity pool |
| `network_id`, `subnet_id` | Network |
| `kubeconfig_command` | Writes the kubeconfig entry |
| `db_private_ip`, `db_instance_name` | Cloud SQL |
| `redis_host` | Memorystore |
| `artifacts_bucket` | Cloud Storage bucket |
| `app_service_account_email` | App Google service account |
| `secret_manager_secret_ids` | Secret Manager secrets |
| `app_url`, `ingress_load_balancer_hint` | Public URL and the DNS target command |

## Secrets and state

Generated passwords, the HMAC secret and the app keys live in the Terraform state. Use an encrypted remote state (a Cloud Storage bucket with versioning and restricted access). **Back up `secrets-key` outside Google Cloud**: without it, stored secrets cannot be read after a restore.

## Cost notes

The biggest lines of a default install are: three `e2-standard-4` nodes, a regional HA Cloud SQL instance, a STANDARD_HA Memorystore instance, Cloud NAT and the GKE cluster fee. For a test: `db_high_availability = false`, `redis_tier = "BASIC"`, smaller machine types. GPU nodes are billed while running; keep `gpu_node_min_total = 0`. Check current prices with the Google Cloud pricing calculator.

## Destroy safely

1. Export the database and copy the bucket if you need the data. Keep a copy of `secrets-key`.
2. Remove the chart and the ingress controller first so the load balancer they created is deleted: `terraform destroy -target='module.mymlflow.helm_release.mymlflow[0]' -target='module.mymlflow.helm_release.ingress_nginx[0]'`.
3. Set `db_deletion_protection = false` and `cluster_deletion_protection = false`, and apply.
4. Set `bucket_force_destroy = true` and apply, or empty the bucket.
5. Run `terraform destroy`. Cloud SQL automated backups are deleted with the instance; export first. The KMS key ring stays (Google Cloud never deletes key rings); its key versions are scheduled for destruction.
