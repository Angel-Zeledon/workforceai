# Module `azure-aks`

Production mymlflow on Azure from zero: network, Kubernetes, managed database, cache, storage, workload identity, secrets and the Helm chart. It mirrors `../aws-eks`.
Works with Terraform >= 1.5 and OpenTofu >= 1.6. All resources are plain `azurerm_*` resources; no community modules. Validated with the `hashicorp/azurerm` provider 4.60 and 4.81.

## What it creates

| Area | Resources |
|------|-----------|
| Network | Resource group, virtual network, node subnet (/18), PostgreSQL subnet delegated to flexible servers, private endpoint subnet; NSGs that accept PostgreSQL (5432) and Redis (10000) traffic only from the node subnet |
| Kubernetes | AKS: Entra ID sign-in with Azure RBAC (local accounts off), OIDC issuer + workload identity, Azure CNI overlay with Cilium (enforces NetworkPolicy), authorized IP ranges on the API endpoint, automatic patch upgrades, user-assigned control plane identity. Autoscaled CPU node pool; optional GPU node pool (taint `nvidia.com/gpu=present:NoSchedule`, label `mymlflow.io/pool=gpu`, driver installed by AKS, device plugin by Helm) |
| Database | PostgreSQL flexible server: private access (delegated subnet + private DNS zone), TLS required, zone-redundant HA option, backups 7-35 days, optional geo-redundant backups, CanNotDelete lock, generated password |
| Cache | Azure Managed Redis: TLS only, access key, no public access, private endpoint + private DNS zone, HA option, `NoEviction` |
| Storage | Storage account (ZRS, TLS 1.2, no public blobs, shared keys disabled, versioning, soft delete) and private container `artifacts` |
| Access | App managed identity federated with the app Kubernetes service account, `Storage Blob Data Contributor` on the one container |
| Secrets | Key Vault (purge protection, soft delete): `<name>-app` (`jwt-secret`, `secrets-key`), `<name>-database`, `<name>-redis` |
| Chart | Optional `helm_release` of `infra/helm/pycaret`, plus ingress-nginx and the NVIDIA device plugin |

## Differences from the AWS module

- **Artifacts go to an S3-compatible store you provide.** The app reads and writes object storage through the S3 API only; Azure Blob Storage does not speak it. Set `s3_endpoint`, `s3_bucket`, `s3_region` and, if the store needs static keys, `s3_access_key` / `s3_secret_key` (through `TF_VAR_...` environment variables, never in a file). With keys, the module stores them in the Secret `<release>-s3` (`externalS3.existingSecret`). The Storage account, container and federated identity are created ready for a native Blob backend and for tools that use workload identity; set `create_blob_storage = false` to skip them.
- **Workload identity needs a pod label** (`azure.workload.identity/use: "true"`) that the chart cannot set yet. The service account carries the `azure.workload.identity/client-id` annotation; nothing in the app needs the token today.
- **Redis** is Azure Managed Redis on port 10000 (Azure Cache for Redis is being retired). The chart's `networkPolicy.egress.allowedPorts` is set to `[443, 5432, 10000]` for when network policies are turned on.
- **Kubernetes secrets** are encrypted at rest by AKS with platform keys; the module does not configure a customer-managed KMS key (AWS uses one).
- **metrics-server** ships with AKS, so the API and worker autoscalers work without an add-on.
- Terraform reaches the cluster with your Entra ID sign-in (`kubelogin`); the module grants the identity running Terraform `Azure Kubernetes Service RBAC Cluster Admin`. Role assignments can take a few minutes to apply, which the two-step first apply absorbs.

## Usage

```hcl
module "mymlflow" {
  source = "../../modules/azure-aks"

  location                        = "westeurope"
  domain                          = "mlflow.example.com"
  api_server_authorized_ip_ranges = ["203.0.113.10/32"]
  image_tag                       = "1.0.0"

  s3_endpoint = "https://s3.eu-west-1.amazonaws.com"
  s3_bucket   = "my-mymlflow-artifacts"
  s3_region   = "eu-west-1"
}
```

The caller configures the `azurerm`, `kubernetes` and `helm` providers (the latter two through `kubelogin`). See `../../examples/azure-aks-production`.
A brand-new cluster does not exist yet when providers are configured, so do the first apply in two steps:

```bash
terraform apply -var install_chart=false -var install_ingress_nginx=false
terraform apply
```

After the second apply, `kubectl -n ingress-nginx get svc` shows the load balancer IP. Create a DNS A record from your domain to it. HTTPS needs cert-manager and a cluster issuer in the cluster; the module does not install it.

## Inputs

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `location` | string | required | Azure region |
| `name` | string | `mymlflow` | Name prefix (max 20 characters) |
| `resource_group_name` | string | `""` | Resource group (empty = `<name>-rg`) |
| `tags` | map(string) | `{}` | Extra tags |
| `domain` | string | required | Public host name of the app |
| `zones` | list(string) | `["1","2","3"]` | Availability zones |
| `vnet_cidr` | string | `10.40.0.0/16` | Virtual network |
| `pod_cidr` / `service_cidr` / `dns_service_ip` | string | `10.244.0.0/16` / `10.41.0.0/16` / `10.41.0.10` | Cluster ranges |
| `kubernetes_version` | string | `""` | Kubernetes version (empty = AKS default) |
| `automatic_upgrade_channel` | string | `patch` | AKS upgrade channel |
| `aks_sku_tier` | string | `Standard` | Control plane tier (SLA) |
| `api_server_authorized_ip_ranges` | list(string) | `[]` | Who can reach the API endpoint. Restrict it |
| `cluster_admin_object_ids` | list(string) | `[]` | Extra cluster admins (Entra object IDs) |
| `cpu_node_vm_size` | string | `Standard_D4s_v5` | CPU node size |
| `cpu_node_min_count` / `cpu_node_count` / `cpu_node_max_count` | number | `3` / `3` / `6` | CPU pool size |
| `node_disk_size_gb` | number | `128` | Node OS disk |
| `enable_gpu_node_pool` | bool | `false` | Create the GPU node pool |
| `gpu_node_vm_size` | string | `Standard_NC4as_T4_v3` | GPU node size |
| `gpu_node_zones` | list(string) | `[]` | GPU zones |
| `gpu_node_min_count` / `gpu_node_max_count` | number | `0` / `2` | GPU pool size |
| `db_version` | string | `16` | PostgreSQL major version |
| `db_sku_name` | string | `GP_Standard_D2ds_v5` | Flexible server SKU |
| `db_storage_mb` | number | `131072` | Storage (grows automatically) |
| `db_high_availability` | bool | `true` | Zone-redundant HA |
| `db_backup_retention_days` | number | `14` | Backup retention (7-35) |
| `db_geo_redundant_backup` | bool | `false` | Backups in the paired region |
| `db_deletion_protection` | bool | `true` | CanNotDelete lock |
| `db_name` / `db_username` | string | `mlflow` | Database and login |
| `redis_sku_name` | string | `Balanced_B1` | Azure Managed Redis SKU |
| `redis_high_availability` | bool | `true` | Redis replication |
| `create_blob_storage` | bool | `true` | Storage account, container and its identity binding |
| `blob_soft_delete_days` | number | `14` | Blob and container soft delete |
| `s3_endpoint` / `s3_bucket` / `s3_region` | string | `""` / `""` / `us-east-1` | The app's S3-compatible artifact store (bucket required with the chart) |
| `s3_access_key` / `s3_secret_key` | string (sensitive) | `""` | Static keys of that store, if it needs them |
| `key_vault_purge_protection` | bool | `true` | Key Vault purge protection |
| `key_vault_soft_delete_days` | number | `7` | Key Vault soft delete (7-90) |
| `install_ingress_nginx` | bool | `true` | Install ingress-nginx |
| `install_nvidia_device_plugin` | bool | `true` | Install the NVIDIA device plugin (with GPU nodes) |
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
| `resource_group_name` | Resource group |
| `cluster_name`, `cluster_endpoint`, `cluster_ca_certificate` | Cluster details for provider setup |
| `oidc_issuer_url` | Workload identity issuer |
| `vnet_id`, `nodes_subnet_id` | Network |
| `kubeconfig_command` | Writes the kubeconfig entry |
| `db_fqdn`, `db_server_name` | PostgreSQL |
| `redis_hostname` | Azure Managed Redis |
| `storage_account_name` | Artifacts Storage account |
| `app_identity_client_id` | App managed identity |
| `key_vault_name` | Key Vault |
| `app_url`, `ingress_load_balancer_hint` | Public URL and the DNS target command |

## Secrets and state

Generated passwords, access keys and the app keys live in the Terraform state. Use an encrypted remote state (an Azure Storage container with versioning and restricted access). **Back up `secrets-key` outside Azure**: without it, stored secrets cannot be read after a restore.

## Cost notes

The biggest lines of a default install are: three `Standard_D4s_v5` nodes, the AKS Standard tier, a zone-redundant `GP_Standard_D2ds_v5` server (billed twice: primary and standby), Azure Managed Redis with HA, and the load balancer. For a test: `aks_sku_tier = "Free"`, `db_high_availability = false`, `redis_high_availability = false`, smaller sizes. GPU nodes are billed while running; keep `gpu_node_min_count = 0`. Check current prices with the Azure pricing calculator.

## Destroy safely

1. Back up the database (on-demand backup or `pg_dump`) and copy the artifact store if you need the data. Keep a copy of `secrets-key`.
2. Remove the chart and the ingress controller first: `terraform destroy -target='module.mymlflow.helm_release.mymlflow[0]' -target='module.mymlflow.helm_release.ingress_nginx[0]'`.
3. Set `db_deletion_protection = false` and apply (removes the lock).
4. Run `terraform destroy`. Key Vault and its secrets stay soft-deleted for `key_vault_soft_delete_days` (with purge protection they cannot be purged earlier); a new stack gets a new random suffix, so names do not collide.
