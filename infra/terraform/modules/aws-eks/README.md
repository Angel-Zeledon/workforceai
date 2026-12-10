# Module `aws-eks`

Production mymlflow on AWS from zero: network, Kubernetes, managed database, cache, object storage, access roles, secrets and the Helm chart.
Works with Terraform >= 1.5 and OpenTofu >= 1.6. All resources are plain `aws_*` resources; no community modules.

## What it creates

| Area | Resources |
|------|-----------|
| Network | VPC, 2-3 public and private subnets, internet gateway, NAT gateway (one shared or one per zone), S3 gateway endpoint |
| Kubernetes | EKS cluster (KMS-encrypted secrets, audit logs), managed CPU node group, optional GPU node group (taint `nvidia.com/gpu=present:NoSchedule`, label `mymlflow.io/pool=gpu`), core add-ons, OIDC provider for IRSA |
| Database | RDS PostgreSQL: encrypted, private, Multi-AZ option, automated backups, deletion protection, generated password |
| Cache | ElastiCache Redis replication group: encryption at rest and in transit, auth token |
| Storage | S3 artifacts bucket: versioning, SSE, public access block, TLS-only policy, optional version expiry |
| Access | IAM role for the app service account (IRSA), read/write on the one bucket only |
| Secrets | Secrets Manager: `<name>/app` (`jwt-secret`, `secrets-key`), `<name>/database`, `<name>/redis` |
| Firewall | RDS and Redis accept traffic only from the node security group |
| Chart | Optional `helm_release` of `infra/helm/pycaret`, plus ingress-nginx, metrics-server and the NVIDIA device plugin |

## Usage

```hcl
module "mymlflow" {
  source = "../../modules/aws-eks"

  domain                               = "mlflow.example.com"
  cluster_endpoint_public_access_cidrs = ["203.0.113.10/32"]
  image_tag                            = "1.0.0"
}
```

The caller configures the `kubernetes` and `helm` providers from the module outputs. See `../../examples/aws-eks-production`.
A brand-new cluster does not exist yet when providers are configured, so do the first apply in two steps:

```bash
terraform apply -var install_chart=false -var install_ingress_nginx=false
terraform apply
```

After the second apply: `kubectl -n ingress-nginx get svc` shows the load balancer host name. Create a DNS CNAME from your domain to it. HTTPS needs cert-manager and a cluster issuer in the cluster (see the Kubernetes install page); the module does not install it.

## Inputs

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `name` | string | `mymlflow` | Name prefix for every resource |
| `tags` | map(string) | `{}` | Extra tags |
| `domain` | string | required | Public host name of the app |
| `vpc_cidr` | string | `10.40.0.0/16` | VPC CIDR |
| `az_count` | number | `3` | Availability zones (2 or 3) |
| `single_nat_gateway` | bool | `false` | One shared NAT gateway (cheaper) or one per zone |
| `kubernetes_version` | string | `1.30` | EKS version |
| `cluster_endpoint_public_access` | bool | `true` | Public Kubernetes API endpoint |
| `cluster_endpoint_public_access_cidrs` | list(string) | `["0.0.0.0/0"]` | Who can reach the public endpoint. Restrict it |
| `cluster_admin_arns` | list(string) | `[]` | Extra cluster-admin IAM principals |
| `cpu_node_instance_types` | list(string) | `["m6i.xlarge"]` | CPU node types |
| `cpu_node_min_size` / `cpu_node_desired_size` / `cpu_node_max_size` | number | `3` / `3` / `6` | CPU node group size |
| `node_disk_size_gb` | number | `100` | Node root disk |
| `enable_gpu_node_group` | bool | `false` | Create the GPU node group |
| `gpu_node_instance_types` | list(string) | `["g5.xlarge"]` | GPU node types |
| `gpu_node_min_size` / `gpu_node_desired_size` / `gpu_node_max_size` | number | `0` / `1` / `2` | GPU node group size |
| `db_engine_version` | string | `16` | PostgreSQL major version |
| `db_instance_class` | string | `db.m6g.large` | RDS instance class |
| `db_allocated_storage_gb` / `db_max_allocated_storage_gb` | number | `100` / `500` | Storage and autoscaling limit |
| `db_multi_az` | bool | `true` | Multi-AZ standby |
| `db_backup_retention_days` | number | `14` | Automated backup retention (1-35) |
| `db_deletion_protection` | bool | `true` | Block deletion |
| `db_skip_final_snapshot` | bool | `false` | Skip the final snapshot on delete |
| `db_name` / `db_username` | string | `mlflow` | Database and user name |
| `redis_node_type` | string | `cache.t4g.medium` | ElastiCache node type |
| `redis_engine_version` | string | `7.1` | Redis version |
| `redis_num_cache_clusters` | number | `2` | Redis nodes (2+ = replicas and failover) |
| `s3_bucket_name` | string | `""` | Bucket name (empty = generated) |
| `s3_force_destroy` | bool | `false` | Delete the bucket with its objects on destroy |
| `s3_noncurrent_version_expiration_days` | number | `0` | Expire old versions (0 = never) |
| `secrets_recovery_window_days` | number | `7` | Secrets Manager recovery window |
| `install_ingress_nginx` | bool | `true` | Install ingress-nginx |
| `install_nvidia_device_plugin` | bool | `true` | Install the NVIDIA device plugin (with GPU nodes) |
| `install_chart` | bool | `true` | Install the mymlflow chart |
| `chart_path` | string | `""` | Chart directory (empty = this repository's chart) |
| `namespace` / `release_name` / `service_account_name` | string | `mlflow` | Kubernetes names |
| `image_tag` | string | `""` | Release tag (`global.imageTag`) |
| `api_image_repository` / `web_image_repository` | string | `""` | Image repositories (private registry) |
| `gpu_worker_enabled` | bool | `false` | Enable the chart GPU worker (needs GPU nodes) |
| `scheduler_enabled` | bool | `true` | Dedicated scheduler Deployment (`PYCARET_SCHEDULER_ENABLED=false` on API pods) |
| `migrations_enabled` | bool | `true` | Migration hook Job |
| `api_autoscaling_enabled` / `api_min_replicas` / `api_max_replicas` | | `true` / `2` / `6` | API autoscaler |
| `worker_autoscaling_enabled` / `worker_min_replicas` / `worker_max_replicas` | | `true` / `2` / `10` | Worker autoscaler |
| `install_metrics_server` | bool | `true` | Install metrics-server (needed by the autoscalers; EKS lacks it) |
| `extra_helm_values` | any | `{}` | Extra Helm values, deep-merged by Helm |

## Outputs

| Name | Description |
|------|-------------|
| `cluster_name`, `cluster_endpoint`, `cluster_certificate_authority_data` | Cluster details for provider setup |
| `cluster_oidc_provider_arn` | OIDC provider for IRSA |
| `node_security_group_id` | Security group of the nodes |
| `vpc_id`, `private_subnet_ids`, `public_subnet_ids` | Network |
| `kubeconfig_command` | Writes the kubeconfig entry |
| `db_endpoint`, `db_instance_identifier` | RDS |
| `redis_endpoint` | ElastiCache primary endpoint |
| `artifacts_bucket` | S3 bucket |
| `app_role_arn` | IRSA role |
| `app_secret_arn`, `database_secret_arn`, `redis_secret_arn` | Secrets Manager secrets |
| `app_url`, `ingress_load_balancer_hint` | Public URL and the DNS target command |

## Secrets and state

Generated passwords and keys live in the Terraform state (as for any Terraform-managed secret). Use an encrypted remote state with restricted access. **Back up `secrets-key` outside AWS**: without it, stored secrets (connection passwords, provider keys) cannot be read after a restore.

## Cost notes

The biggest lines of a default install (three zones, Multi-AZ) are: three NAT gateways plus data transfer, three `m6i.xlarge` nodes, Multi-AZ `db.m6g.large`, a two-node Redis, and the EKS control plane. Rough order of magnitude: several hundred USD per month before data transfer and GPU nodes.
To cut cost for a test: `single_nat_gateway = true`, `db_multi_az = false`, `redis_num_cache_clusters = 1`, smaller instance types. GPU nodes are billed per hour while running; keep `gpu_node_min_size = 0` and scale them down when idle. Check current prices with the AWS pricing calculator.

## Destroy safely

1. Take a database snapshot and copy the bucket if you need the data. Keep a copy of `secrets-key`.
2. Remove the chart and the ingress controller first, so the load balancer they created is deleted (it would otherwise block deleting the VPC): `terraform destroy -target='module.mymlflow.helm_release.mymlflow[0]' -target='module.mymlflow.helm_release.ingress_nginx[0]'` (use your module name).
3. Set `db_deletion_protection = false` and apply.
4. Set `s3_force_destroy = true` and apply, or empty the bucket (it is versioned: delete all versions).
5. Run `terraform destroy`. The final snapshot is kept unless `db_skip_final_snapshot = true`.
6. Secrets Manager keeps deleted secrets for `secrets_recovery_window_days`; recreating the same name fails until then.
