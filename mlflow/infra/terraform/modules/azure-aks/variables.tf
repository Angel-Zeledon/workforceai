# ---------------------------------------------------------------- general

variable "location" {
  description = "Azure region of every resource, for example westeurope."
  type        = string
}

variable "name" {
  description = "Name prefix for every resource (lowercase letters, digits and hyphens, at most 20 characters so derived names stay within Azure limits)."
  type        = string
  default     = "mymlflow"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,19}$", var.name))
    error_message = "name must start with a letter, use only lowercase letters, digits and hyphens, and be at most 20 characters."
  }
}

variable "resource_group_name" {
  description = "Name of the resource group the module creates. Empty = '<name>-rg'."
  type        = string
  default     = ""
}

variable "tags" {
  description = "Extra tags applied to every taggable resource."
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

variable "zones" {
  description = "Availability zones for the nodes and the database high-availability pair. Empty list for regions without zones."
  type        = list(string)
  default     = ["1", "2", "3"]
}

# ---------------------------------------------------------------- network

variable "vnet_cidr" {
  description = "Address space of the new virtual network."
  type        = string
  default     = "10.40.0.0/16"

  validation {
    condition     = can(cidrhost(var.vnet_cidr, 0)) && tonumber(split("/", var.vnet_cidr)[1]) <= 20
    error_message = "vnet_cidr must be a valid CIDR with a prefix of /20 or larger (for example /16)."
  }
}

variable "pod_cidr" {
  description = "Pod address range (Azure CNI overlay: not part of the virtual network, must not overlap it)."
  type        = string
  default     = "10.244.0.0/16"
}

variable "service_cidr" {
  description = "Kubernetes service address range. Must not overlap the virtual network or the pod range."
  type        = string
  default     = "10.41.0.0/16"
}

variable "dns_service_ip" {
  description = "IP of the cluster DNS service, inside service_cidr."
  type        = string
  default     = "10.41.0.10"
}

# ---------------------------------------------------------------- AKS

variable "kubernetes_version" {
  description = "Kubernetes version of the cluster, for example 1.31. Empty = the AKS default."
  type        = string
  default     = ""

  validation {
    condition     = var.kubernetes_version == "" || can(regex("^1\\.[0-9]{2}", var.kubernetes_version))
    error_message = "kubernetes_version must be empty or look like 1.31."
  }
}

variable "automatic_upgrade_channel" {
  description = "AKS automatic upgrade channel: none, patch, stable, rapid or node-image."
  type        = string
  default     = "patch"

  validation {
    condition     = contains(["none", "patch", "stable", "rapid", "node-image"], var.automatic_upgrade_channel)
    error_message = "automatic_upgrade_channel must be none, patch, stable, rapid or node-image."
  }
}

variable "aks_sku_tier" {
  description = "AKS control plane tier: Free (no SLA) or Standard (uptime SLA, recommended for production)."
  type        = string
  default     = "Standard"

  validation {
    condition     = contains(["Free", "Standard", "Premium"], var.aks_sku_tier)
    error_message = "aks_sku_tier must be Free, Standard or Premium."
  }
}

variable "api_server_authorized_ip_ranges" {
  description = "CIDR blocks allowed to reach the Kubernetes API endpoint. Restrict this to your office or CI addresses. Empty = no restriction."
  type        = list(string)
  default     = []
}

variable "cluster_admin_object_ids" {
  description = "Microsoft Entra object IDs (users, groups or service principals) that get 'Azure Kubernetes Service RBAC Cluster Admin' on the cluster, in addition to the identity running Terraform."
  type        = list(string)
  default     = []
}

variable "cpu_node_vm_size" {
  description = "VM size of the CPU (system) node pool (API, web, scheduler, CPU workers)."
  type        = string
  default     = "Standard_D4s_v5"
}

variable "cpu_node_min_count" {
  description = "Minimum number of CPU nodes."
  type        = number
  default     = 3
}

variable "cpu_node_count" {
  description = "Initial number of CPU nodes. Later changes are ignored so the autoscaler can manage the pool."
  type        = number
  default     = 3
}

variable "cpu_node_max_count" {
  description = "Maximum number of CPU nodes."
  type        = number
  default     = 6
}

variable "node_disk_size_gb" {
  description = "OS disk size of every node in GB."
  type        = number
  default     = 128
}

variable "enable_gpu_node_pool" {
  description = "Create an optional GPU node pool (tainted nvidia.com/gpu=present:NoSchedule, label mymlflow.io/pool=gpu) for GPU workers."
  type        = bool
  default     = false
}

variable "gpu_node_vm_size" {
  description = "VM size of the GPU node pool, for example Standard_NC4as_T4_v3."
  type        = string
  default     = "Standard_NC4as_T4_v3"
}

variable "gpu_node_zones" {
  description = "Zones of the GPU node pool (GPU sizes are not offered in every zone). Empty = no zone pinning."
  type        = list(string)
  default     = []
}

variable "gpu_node_min_count" {
  description = "Minimum number of GPU nodes (0 lets the pool scale to zero)."
  type        = number
  default     = 0
}

variable "gpu_node_max_count" {
  description = "Maximum number of GPU nodes."
  type        = number
  default     = 2
}

# ---------------------------------------------------------------- database

variable "db_version" {
  description = "PostgreSQL major version of the flexible server."
  type        = string
  default     = "16"
}

variable "db_sku_name" {
  description = "Flexible server SKU, for example GP_Standard_D2ds_v5 (high availability needs a General Purpose or Memory Optimized SKU)."
  type        = string
  default     = "GP_Standard_D2ds_v5"
}

variable "db_storage_mb" {
  description = "Flexible server storage in MB (grows automatically)."
  type        = number
  default     = 131072
}

variable "db_high_availability" {
  description = "Zone-redundant high availability (standby in another zone). Recommended for production."
  type        = bool
  default     = true
}

variable "db_backup_retention_days" {
  description = "Days to keep automated backups (7 to 35)."
  type        = number
  default     = 14

  validation {
    condition     = var.db_backup_retention_days >= 7 && var.db_backup_retention_days <= 35
    error_message = "db_backup_retention_days must be between 7 and 35."
  }
}

variable "db_geo_redundant_backup" {
  description = "Store backups in the paired region too (cannot be changed after creation)."
  type        = bool
  default     = false
}

variable "db_deletion_protection" {
  description = "Put a CanNotDelete lock on the database server. Set to false (and apply) before terraform destroy."
  type        = bool
  default     = true
}

variable "db_name" {
  description = "Name of the application database."
  type        = string
  default     = "mlflow"
}

variable "db_username" {
  description = "Administrator login of the flexible server, used by the app."
  type        = string
  default     = "mlflow"
}

# ---------------------------------------------------------------- redis

variable "redis_sku_name" {
  description = "Azure Managed Redis SKU, for example Balanced_B1 or MemoryOptimized_M10."
  type        = string
  default     = "Balanced_B1"
}

variable "redis_high_availability" {
  description = "Replicate Azure Managed Redis across nodes (recommended for production)."
  type        = bool
  default     = true
}

# ---------------------------------------------------------------- object storage

variable "create_blob_storage" {
  description = "Create a Storage account and container for artifacts, with a workload identity that can read and write it. The app does not read Azure Blob yet (it speaks the S3 API); see the README."
  type        = bool
  default     = true
}

variable "blob_soft_delete_days" {
  description = "Days deleted blobs and containers are kept (soft delete)."
  type        = number
  default     = 14
}

variable "s3_endpoint" {
  description = "Endpoint of the S3-compatible object store the app uses for artifacts. Empty = AWS S3."
  type        = string
  default     = ""
}

variable "s3_bucket" {
  description = "Bucket of the S3-compatible object store. Required when install_chart is true."
  type        = string
  default     = ""
}

variable "s3_region" {
  description = "Region of the S3-compatible object store."
  type        = string
  default     = "us-east-1"
}

variable "s3_access_key" {
  description = "Access key of the S3-compatible object store. Pass it through TF_VAR_s3_access_key, never in a committed file."
  type        = string
  default     = ""
  sensitive   = true
}

variable "s3_secret_key" {
  description = "Secret key of the S3-compatible object store. Pass it through TF_VAR_s3_secret_key, never in a committed file."
  type        = string
  default     = ""
  sensitive   = true
}

# ---------------------------------------------------------------- secrets

variable "key_vault_purge_protection" {
  description = "Enable purge protection on the Key Vault (deleted secrets cannot be purged before the retention ends). Recommended for production."
  type        = bool
  default     = true
}

variable "key_vault_soft_delete_days" {
  description = "Days Key Vault keeps deleted secrets (7 to 90)."
  type        = number
  default     = 7

  validation {
    condition     = var.key_vault_soft_delete_days >= 7 && var.key_vault_soft_delete_days <= 90
    error_message = "key_vault_soft_delete_days must be between 7 and 90."
  }
}

# ---------------------------------------------------------------- Kubernetes add-ons and chart

variable "install_ingress_nginx" {
  description = "Install the ingress-nginx controller (behind an Azure load balancer) with Helm."
  type        = bool
  default     = true
}

variable "install_nvidia_device_plugin" {
  description = "Install the NVIDIA device plugin with Helm. Only used when enable_gpu_node_pool is true."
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
  description = "Kubernetes service account used by the app pods; it is federated with the app managed identity (workload identity)."
  type        = string
  default     = "mlflow"
}

variable "image_tag" {
  description = "Image tag of the mymlflow release to deploy (global.imageTag)."
  type        = string
  default     = ""
}

variable "api_image_repository" {
  description = "Image repository for api and worker. Empty = chart default. Use this for a private or mirrored registry (Azure Container Registry)."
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
  description = "Create a HorizontalPodAutoscaler for the API (chart api.autoscaling.enabled). AKS ships metrics-server."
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
  description = "Create a HorizontalPodAutoscaler for the CPU workers (chart worker.autoscaling.enabled). AKS ships metrics-server."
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
