# ---------------------------------------------------------------- general

variable "name" {
  description = "Name prefix for every resource (lowercase letters, digits and hyphens)."
  type        = string
  default     = "mymlflow"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,30}$", var.name))
    error_message = "name must start with a letter, use only lowercase letters, digits and hyphens, and be at most 31 characters."
  }
}

variable "tags" {
  description = "Extra tags applied to every taggable resource."
  type        = map(string)
  default     = {}
}

variable "domain" {
  description = "Public host name of the app (for example mlflow.example.com). DNS must point to the ingress load balancer after apply."
  type        = string

  validation {
    condition     = can(regex("^([a-z0-9]([a-z0-9-]*[a-z0-9])?\\.)+[a-z]{2,}$", var.domain))
    error_message = "domain must be a valid lowercase host name such as mlflow.example.com."
  }
}

# ---------------------------------------------------------------- network

variable "vpc_cidr" {
  description = "CIDR block of the new VPC. Must be a /16 to /20 block."
  type        = string
  default     = "10.40.0.0/16"

  validation {
    condition     = can(cidrhost(var.vpc_cidr, 0)) && tonumber(split("/", var.vpc_cidr)[1]) <= 20
    error_message = "vpc_cidr must be a valid CIDR with a prefix of /20 or larger (for example /16)."
  }
}

variable "az_count" {
  description = "Number of availability zones to use (2 or 3). Production should use 3."
  type        = number
  default     = 3

  validation {
    condition     = var.az_count >= 2 && var.az_count <= 3
    error_message = "az_count must be 2 or 3."
  }
}

variable "single_nat_gateway" {
  description = "true = one shared NAT gateway (cheaper, one point of failure). false = one NAT gateway per availability zone."
  type        = bool
  default     = false
}

# ---------------------------------------------------------------- EKS

variable "kubernetes_version" {
  description = "Kubernetes version of the EKS control plane, for example 1.30."
  type        = string
  default     = "1.30"

  validation {
    condition     = can(regex("^1\\.[0-9]{2}$", var.kubernetes_version))
    error_message = "kubernetes_version must look like 1.30."
  }
}

variable "cluster_endpoint_public_access" {
  description = "Expose the Kubernetes API endpoint on the internet (restricted by cluster_endpoint_public_access_cidrs). The private endpoint is always enabled."
  type        = bool
  default     = true
}

variable "cluster_endpoint_public_access_cidrs" {
  description = "CIDR blocks allowed to reach the public Kubernetes API endpoint. Restrict this to your office or CI addresses."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "cluster_admin_arns" {
  description = "IAM principal ARNs (users or roles) that get cluster-admin access to the cluster, in addition to the identity running Terraform."
  type        = list(string)
  default     = []
}

variable "cpu_node_instance_types" {
  description = "Instance types of the managed CPU node group (API, web, scheduler, CPU workers)."
  type        = list(string)
  default     = ["m6i.xlarge"]
}

variable "cpu_node_min_size" {
  description = "Minimum number of CPU nodes."
  type        = number
  default     = 3
}

variable "cpu_node_desired_size" {
  description = "Initial number of CPU nodes. Later changes are ignored so an autoscaler can manage the group."
  type        = number
  default     = 3
}

variable "cpu_node_max_size" {
  description = "Maximum number of CPU nodes."
  type        = number
  default     = 6
}

variable "node_disk_size_gb" {
  description = "Root disk size of every node in GB."
  type        = number
  default     = 100
}

variable "enable_gpu_node_group" {
  description = "Create an optional GPU node group (tainted nvidia.com/gpu=present:NoSchedule) for GPU workers."
  type        = bool
  default     = false
}

variable "gpu_node_instance_types" {
  description = "Instance types of the GPU node group."
  type        = list(string)
  default     = ["g5.xlarge"]
}

variable "gpu_node_min_size" {
  description = "Minimum number of GPU nodes (0 lets the group scale to zero with an autoscaler)."
  type        = number
  default     = 0
}

variable "gpu_node_desired_size" {
  description = "Initial number of GPU nodes."
  type        = number
  default     = 1
}

variable "gpu_node_max_size" {
  description = "Maximum number of GPU nodes."
  type        = number
  default     = 2
}

# ---------------------------------------------------------------- database

variable "db_engine_version" {
  description = "PostgreSQL major version of the RDS instance."
  type        = string
  default     = "16"
}

variable "db_instance_class" {
  description = "RDS instance class."
  type        = string
  default     = "db.m6g.large"
}

variable "db_allocated_storage_gb" {
  description = "Initial RDS storage in GB."
  type        = number
  default     = 100
}

variable "db_max_allocated_storage_gb" {
  description = "Upper limit for RDS storage autoscaling in GB (0 disables autoscaling)."
  type        = number
  default     = 500
}

variable "db_multi_az" {
  description = "Run RDS in Multi-AZ mode (standby in another zone). Recommended for production."
  type        = bool
  default     = true
}

variable "db_backup_retention_days" {
  description = "Days to keep automated RDS backups (1 to 35)."
  type        = number
  default     = 14

  validation {
    condition     = var.db_backup_retention_days >= 1 && var.db_backup_retention_days <= 35
    error_message = "db_backup_retention_days must be between 1 and 35."
  }
}

variable "db_deletion_protection" {
  description = "Block deletion of the RDS instance. Set to false (and apply) before terraform destroy."
  type        = bool
  default     = true
}

variable "db_skip_final_snapshot" {
  description = "Skip the final snapshot when the instance is deleted. Keep false for production."
  type        = bool
  default     = false
}

variable "db_name" {
  description = "Name of the application database."
  type        = string
  default     = "mlflow"
}

variable "db_username" {
  description = "Master user name of the database."
  type        = string
  default     = "mlflow"
}

# ---------------------------------------------------------------- redis

variable "redis_node_type" {
  description = "ElastiCache node type."
  type        = string
  default     = "cache.t4g.medium"
}

variable "redis_engine_version" {
  description = "ElastiCache Redis engine version."
  type        = string
  default     = "7.1"
}

variable "redis_num_cache_clusters" {
  description = "Number of Redis nodes (1 = no replica; 2 or more enables replicas and automatic failover)."
  type        = number
  default     = 2

  validation {
    condition     = var.redis_num_cache_clusters >= 1 && var.redis_num_cache_clusters <= 6
    error_message = "redis_num_cache_clusters must be between 1 and 6."
  }
}

# ---------------------------------------------------------------- object storage

variable "s3_bucket_name" {
  description = "Name of the artifacts bucket. Empty = generate '<name>-artifacts-<account id>'."
  type        = string
  default     = ""
}

variable "s3_force_destroy" {
  description = "Allow terraform destroy to delete the bucket even when it holds objects. Keep false for production."
  type        = bool
  default     = false
}

variable "s3_noncurrent_version_expiration_days" {
  description = "Delete old object versions after this many days (0 = keep every version forever)."
  type        = number
  default     = 0
}

# ---------------------------------------------------------------- secrets

variable "secrets_recovery_window_days" {
  description = "Days Secrets Manager keeps a deleted secret before removing it (0 = delete immediately, 7 to 30 otherwise)."
  type        = number
  default     = 7

  validation {
    condition     = var.secrets_recovery_window_days == 0 || (var.secrets_recovery_window_days >= 7 && var.secrets_recovery_window_days <= 30)
    error_message = "secrets_recovery_window_days must be 0 or between 7 and 30."
  }
}

# ---------------------------------------------------------------- Kubernetes add-ons and chart

variable "install_ingress_nginx" {
  description = "Install the ingress-nginx controller (behind a network load balancer) with Helm."
  type        = bool
  default     = true
}

variable "install_nvidia_device_plugin" {
  description = "Install the NVIDIA device plugin with Helm. Only used when enable_gpu_node_group is true."
  type        = bool
  default     = true
}

variable "install_chart" {
  description = "Install the mymlflow Helm chart from this module. Set false to create only the infrastructure (the first apply of a brand-new cluster often does this)."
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
  description = "Kubernetes service account used by the app pods; it is bound to the S3 IAM role (IRSA)."
  type        = string
  default     = "mlflow"
}

variable "image_tag" {
  description = "Image tag of the mymlflow release to deploy (global.imageTag)."
  type        = string
  default     = ""
}

variable "api_image_repository" {
  description = "Image repository for api and worker. Empty = chart default. Use this for a private or mirrored registry."
  type        = string
  default     = ""
}

variable "web_image_repository" {
  description = "Image repository for the web app. Empty = chart default."
  type        = string
  default     = ""
}

variable "gpu_worker_enabled" {
  description = "Enable the chart's GPU worker and pin it to the GPU node group. Requires enable_gpu_node_group."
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
  description = "Create a HorizontalPodAutoscaler for the API (chart api.autoscaling.enabled). Needs metrics-server in the cluster."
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
  description = "Create a HorizontalPodAutoscaler for the CPU workers (chart worker.autoscaling.enabled). Needs metrics-server in the cluster."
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

variable "install_metrics_server" {
  description = "Install metrics-server with Helm (EKS does not ship it). The API and worker autoscalers need it."
  type        = bool
  default     = true
}
