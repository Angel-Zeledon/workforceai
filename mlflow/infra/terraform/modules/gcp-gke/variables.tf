# ---------------------------------------------------------------- general

variable "project_id" {
  description = "ID of the Google Cloud project that receives every resource."
  type        = string
}

variable "region" {
  description = "Region of the cluster, database, cache and bucket, for example europe-west1. The cluster is regional (nodes in three zones)."
  type        = string
}

variable "name" {
  description = "Name prefix for every resource (lowercase letters, digits and hyphens, at most 20 characters so derived names stay within Google Cloud limits)."
  type        = string
  default     = "mymlflow"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,19}$", var.name))
    error_message = "name must start with a letter, use only lowercase letters, digits and hyphens, and be at most 20 characters."
  }
}

variable "labels" {
  description = "Extra labels applied to every resource that supports labels."
  type        = map(string)
  default     = {}
}

variable "domain" {
  description = "Public host name of the app (for example mlflow.example.com). DNS must point to the ingress load balancer IP after apply."
  type        = string

  validation {
    condition     = can(regex("^([a-z0-9]([a-z0-9-]*[a-z0-9])?\\.)+[a-z]{2,}$", var.domain))
    error_message = "domain must be a valid lowercase host name such as mlflow.example.com."
  }
}

variable "enable_apis" {
  description = "Enable the Google Cloud APIs this module needs (compute, container, sqladmin, servicenetworking, redis, secretmanager, cloudkms, iam). They are left enabled on destroy."
  type        = bool
  default     = true
}

# ---------------------------------------------------------------- network

variable "subnet_cidr" {
  description = "Primary CIDR of the node subnet."
  type        = string
  default     = "10.40.0.0/20"

  validation {
    condition     = can(cidrhost(var.subnet_cidr, 0))
    error_message = "subnet_cidr must be a valid CIDR."
  }
}

variable "pods_cidr" {
  description = "Secondary range of the node subnet used for pod IPs (VPC-native cluster)."
  type        = string
  default     = "10.48.0.0/14"

  validation {
    condition     = can(cidrhost(var.pods_cidr, 0))
    error_message = "pods_cidr must be a valid CIDR."
  }
}

variable "services_cidr" {
  description = "Secondary range of the node subnet used for Kubernetes service IPs."
  type        = string
  default     = "10.52.0.0/20"

  validation {
    condition     = can(cidrhost(var.services_cidr, 0))
    error_message = "services_cidr must be a valid CIDR."
  }
}

variable "master_ipv4_cidr_block" {
  description = "/28 range for the private control plane endpoint. Must not overlap the other ranges."
  type        = string
  default     = "172.16.0.0/28"

  validation {
    condition     = can(cidrhost(var.master_ipv4_cidr_block, 0)) && endswith(var.master_ipv4_cidr_block, "/28")
    error_message = "master_ipv4_cidr_block must be a /28 CIDR."
  }
}

variable "private_service_access_prefix_length" {
  description = "Prefix length of the range reserved for private services access (Cloud SQL and Memorystore private IPs)."
  type        = number
  default     = 16
}

# ---------------------------------------------------------------- GKE

variable "release_channel" {
  description = "GKE release channel: RAPID, REGULAR or STABLE. GKE upgrades the control plane and nodes along it."
  type        = string
  default     = "REGULAR"

  validation {
    condition     = contains(["RAPID", "REGULAR", "STABLE"], var.release_channel)
    error_message = "release_channel must be RAPID, REGULAR or STABLE."
  }
}

variable "kubernetes_version" {
  description = "Minimum Kubernetes version of the control plane, for example 1.31. Empty = the release channel default."
  type        = string
  default     = ""

  validation {
    condition     = var.kubernetes_version == "" || can(regex("^1\\.[0-9]{2}", var.kubernetes_version))
    error_message = "kubernetes_version must be empty or look like 1.31."
  }
}

variable "cluster_endpoint_public_access" {
  description = "Expose the Kubernetes API endpoint on the internet (restricted by master_authorized_cidrs). Nodes are always private."
  type        = bool
  default     = true
}

variable "master_authorized_cidrs" {
  description = "CIDR blocks allowed to reach the Kubernetes API endpoint. Restrict this to your office or CI addresses."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "cluster_admin_members" {
  description = "IAM members (for example user:ops@example.com or group:platform@example.com) that get roles/container.admin on the project, in addition to the identity running Terraform."
  type        = list(string)
  default     = []
}

variable "cluster_deletion_protection" {
  description = "Block terraform destroy of the GKE cluster. Set to false (and apply) before destroying."
  type        = bool
  default     = true
}

variable "gke_secrets_encryption" {
  description = "Encrypt Kubernetes secrets in etcd with a Cloud KMS key (application-layer secrets encryption)."
  type        = bool
  default     = true
}

variable "cpu_machine_type" {
  description = "Machine type of the CPU node pool (API, web, scheduler, CPU workers)."
  type        = string
  default     = "e2-standard-4"
}

variable "cpu_node_count_per_zone" {
  description = "Initial CPU nodes per zone (the regional pool spans three zones). Later changes are ignored so the autoscaler can manage the pool."
  type        = number
  default     = 1
}

variable "cpu_node_min_total" {
  description = "Minimum number of CPU nodes across all zones."
  type        = number
  default     = 3
}

variable "cpu_node_max_total" {
  description = "Maximum number of CPU nodes across all zones."
  type        = number
  default     = 6
}

variable "node_disk_size_gb" {
  description = "Boot disk size of every node in GB."
  type        = number
  default     = 100
}

variable "enable_gpu_node_pool" {
  description = "Create an optional GPU node pool (tainted nvidia.com/gpu=present:NoSchedule, label mymlflow.io/pool=gpu) for GPU workers. GKE installs the driver and device plugin."
  type        = bool
  default     = false
}

variable "gpu_machine_type" {
  description = "Machine type of the GPU node pool. Must match the accelerator (for example g2-standard-8 with nvidia-l4, n1-standard-8 with nvidia-tesla-t4)."
  type        = string
  default     = "g2-standard-8"
}

variable "gpu_accelerator_type" {
  description = "GPU type attached to each GPU node, for example nvidia-l4 or nvidia-tesla-t4."
  type        = string
  default     = "nvidia-l4"
}

variable "gpu_accelerator_count" {
  description = "GPUs per GPU node."
  type        = number
  default     = 1
}

variable "gpu_node_locations" {
  description = "Zones of the GPU node pool (GPU types are not offered in every zone). Empty = the cluster zones."
  type        = list(string)
  default     = []
}

variable "gpu_node_min_total" {
  description = "Minimum number of GPU nodes across zones (0 lets the pool scale to zero)."
  type        = number
  default     = 0
}

variable "gpu_node_max_total" {
  description = "Maximum number of GPU nodes across zones."
  type        = number
  default     = 2
}

# ---------------------------------------------------------------- database

variable "db_version" {
  description = "PostgreSQL major version of the Cloud SQL instance."
  type        = string
  default     = "16"
}

variable "db_tier" {
  description = "Cloud SQL machine tier, for example db-custom-2-7680 (2 vCPU, 7.5 GB)."
  type        = string
  default     = "db-custom-2-7680"
}

variable "db_disk_size_gb" {
  description = "Initial Cloud SQL disk size in GB (grows automatically)."
  type        = number
  default     = 100
}

variable "db_disk_autoresize_limit_gb" {
  description = "Upper limit for automatic disk growth in GB (0 = no limit)."
  type        = number
  default     = 500
}

variable "db_high_availability" {
  description = "Regional (high availability) Cloud SQL instance with a standby in another zone. Recommended for production."
  type        = bool
  default     = true
}

variable "db_backup_retention_count" {
  description = "Number of automated daily backups to keep (1 to 365)."
  type        = number
  default     = 14

  validation {
    condition     = var.db_backup_retention_count >= 1 && var.db_backup_retention_count <= 365
    error_message = "db_backup_retention_count must be between 1 and 365."
  }
}

variable "db_deletion_protection" {
  description = "Block deletion of the Cloud SQL instance (in Terraform and in the Cloud SQL API). Set to false (and apply) before terraform destroy."
  type        = bool
  default     = true
}

variable "db_name" {
  description = "Name of the application database."
  type        = string
  default     = "mlflow"
}

variable "db_username" {
  description = "Name of the application database user."
  type        = string
  default     = "mlflow"
}

# ---------------------------------------------------------------- redis

variable "redis_tier" {
  description = "Memorystore tier: BASIC (one node) or STANDARD_HA (replica and automatic failover)."
  type        = string
  default     = "STANDARD_HA"

  validation {
    condition     = contains(["BASIC", "STANDARD_HA"], var.redis_tier)
    error_message = "redis_tier must be BASIC or STANDARD_HA."
  }
}

variable "redis_memory_size_gb" {
  description = "Memorystore capacity in GB."
  type        = number
  default     = 2
}

variable "redis_version" {
  description = "Memorystore Redis version, for example REDIS_7_2."
  type        = string
  default     = "REDIS_7_2"
}

variable "redis_transit_encryption" {
  description = "TLS between the pods and Memorystore. The chart cannot mount the Memorystore CA, so the connection URL disables certificate verification (traffic is still encrypted and stays in the VPC)."
  type        = bool
  default     = true
}

# ---------------------------------------------------------------- object storage

variable "bucket_name" {
  description = "Name of the artifacts bucket. Empty = generate '<name>-artifacts-<project id>'."
  type        = string
  default     = ""
}

variable "bucket_force_destroy" {
  description = "Allow terraform destroy to delete the bucket even when it holds objects. Keep false for production."
  type        = bool
  default     = false
}

variable "bucket_noncurrent_version_expiration_days" {
  description = "Delete old object versions after this many days (0 = keep every version forever)."
  type        = number
  default     = 0
}

# ---------------------------------------------------------------- Kubernetes add-ons and chart

variable "install_ingress_nginx" {
  description = "Install the ingress-nginx controller (behind a Google Cloud network load balancer) with Helm."
  type        = bool
  default     = true
}

variable "install_chart" {
  description = "Install the mymlflow Helm chart from this module. Set false to create only the infrastructure (the first apply of a brand-new cluster does this)."
  type        = bool
  default     = true
}

variable "chart_path" {
  description = "Path to the mymlflow Helm chart directory. Empty = the chart in this repository (infra/helm/pycaret)."
  type        = string
  default     = ""
}

variable "namespace" {
  description = "Kubernetes namespace for mymlflow."
  type        = string
  default     = "mlflow"
}

variable "release_name" {
  description = "Helm release name."
  type        = string
  default     = "mlflow"
}

variable "service_account_name" {
  description = "Kubernetes service account used by the app pods; it is bound to the app Google service account (Workload Identity)."
  type        = string
  default     = "mlflow"
}

variable "image_tag" {
  description = "Image tag of the mymlflow release to deploy (global.imageTag)."
  type        = string
  default     = ""
}

variable "api_image_repository" {
  description = "Image repository for api and worker. Empty = chart default. Use this for a private or mirrored registry (Artifact Registry)."
  type        = string
  default     = ""
}

variable "web_image_repository" {
  description = "Image repository for the web app. Empty = chart default."
  type        = string
  default     = ""
}

variable "gpu_worker_enabled" {
  description = "Enable the chart's GPU worker and pin it to the GPU node pool. Requires enable_gpu_node_pool."
  type        = bool
  default     = false
}

variable "extra_helm_values" {
  description = "Extra Helm values merged on top of the generated ones (a map; it is YAML-encoded)."
  type        = any
  default     = {}
}

# ---------------------------------------------------------------- app settings passed to the chart

variable "scheduler_enabled" {
  description = "Run the periodic scheduler in its own single-replica Deployment (chart scheduler.enabled). The chart then sets PYCARET_SCHEDULER_ENABLED=false on the API pods, so API replicas never duplicate scheduled jobs."
  type        = bool
  default     = true
}

variable "migrations_enabled" {
  description = "Run database migrations as a Helm pre-install/pre-upgrade hook Job (chart migrations.enabled)."
  type        = bool
  default     = true
}

variable "api_autoscaling_enabled" {
  description = "Create a HorizontalPodAutoscaler for the API (chart api.autoscaling.enabled). GKE ships metrics-server."
  type        = bool
  default     = true
}

variable "api_min_replicas" {
  description = "Minimum API replicas when autoscaling is enabled."
  type        = number
  default     = 2
}

variable "api_max_replicas" {
  description = "Maximum API replicas when autoscaling is enabled."
  type        = number
  default     = 6
}

variable "worker_autoscaling_enabled" {
  description = "Create a HorizontalPodAutoscaler for the CPU workers (chart worker.autoscaling.enabled). GKE ships metrics-server."
  type        = bool
  default     = true
}

variable "worker_min_replicas" {
  description = "Minimum CPU worker replicas when autoscaling is enabled."
  type        = number
  default     = 2
}

variable "worker_max_replicas" {
  description = "Maximum CPU worker replicas when autoscaling is enabled."
  type        = number
  default     = 10
}
