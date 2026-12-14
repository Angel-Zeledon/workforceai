# Production-style mymlflow on Google Cloud: VPC, GKE, Cloud SQL, Memorystore,
# Cloud Storage, Workload Identity and the Helm chart. Works with
# Terraform >= 1.5 and OpenTofu >= 1.6.
#
# Two-step first apply (a new cluster does not exist yet when Terraform
# configures the Kubernetes and Helm providers):
#   1. terraform apply -var install_chart=false -var install_ingress_nginx=false
#   2. terraform apply

terraform {
  required_version = ">= 1.5.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 6.10, < 8.0"
    }
    helm = {
      source  = "hashicorp/helm"
      version = ">= 2.12, < 3.0"
    }
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = ">= 2.25, < 3.0"
    }
  }

  # Keep the state in a versioned Cloud Storage bucket (create it once, by hand).
  # backend "gcs" {
  #   bucket = "my-company-terraform-state"
  #   prefix = "mymlflow/production"
  # }
}

variable "project_id" {
  description = "Google Cloud project ID."
  type        = string
}

variable "region" {
  description = "Google Cloud region."
  type        = string
  default     = "europe-west1"
}

variable "domain" {
  description = "Public host name of the app, for example mlflow.example.com."
  type        = string
}

variable "image_tag" {
  description = "Release tag of the mymlflow images."
  type        = string
  default     = ""
}

variable "api_image_repository" {
  description = "Image repository for api and worker (private or mirrored registry). Empty = chart default."
  type        = string
  default     = ""
}

variable "web_image_repository" {
  description = "Image repository for the web app. Empty = chart default."
  type        = string
  default     = ""
}

variable "enable_gpu_node_pool" {
  description = "Create a GPU node pool and enable the GPU worker."
  type        = bool
  default     = false
}

variable "install_chart" {
  description = "Install the Helm chart. Use false for the first apply."
  type        = bool
  default     = true
}

variable "install_ingress_nginx" {
  description = "Install the ingress-nginx controller. Use false for the first apply."
  type        = bool
  default     = true
}

variable "master_authorized_cidrs" {
  description = "CIDR blocks allowed to reach the Kubernetes API from the internet."
  type        = list(string)
}

provider "google" {
  project = var.project_id
  region  = var.region
}

data "google_client_config" "current" {}

provider "kubernetes" {
  host                   = module.mymlflow.cluster_endpoint
  cluster_ca_certificate = base64decode(module.mymlflow.cluster_ca_certificate)
  token                  = data.google_client_config.current.access_token
}

provider "helm" {
  kubernetes {
    host                   = module.mymlflow.cluster_endpoint
    cluster_ca_certificate = base64decode(module.mymlflow.cluster_ca_certificate)
    token                  = data.google_client_config.current.access_token
  }
}

module "mymlflow" {
  source = "../../modules/gcp-gke"

  project_id = var.project_id
  region     = var.region
  name       = "mymlflow"
  domain     = var.domain

  master_authorized_cidrs = var.master_authorized_cidrs

  # Production defaults: regional cluster, HA database and Redis.
  db_high_availability = true
  redis_tier           = "STANDARD_HA"

  enable_gpu_node_pool = var.enable_gpu_node_pool
  gpu_worker_enabled   = var.enable_gpu_node_pool

  install_chart         = var.install_chart
  install_ingress_nginx = var.install_ingress_nginx
  image_tag             = var.image_tag
  api_image_repository  = var.api_image_repository
  web_image_repository  = var.web_image_repository

  labels = {
    environment = "production"
  }
}

output "app_url" {
  description = "Public URL of the app."
  value       = module.mymlflow.app_url
}

output "kubeconfig_command" {
  description = "Command that writes the kubeconfig entry."
  value       = module.mymlflow.kubeconfig_command
}

output "ingress_load_balancer_hint" {
  description = "Command that prints the load balancer IP for the DNS record."
  value       = module.mymlflow.ingress_load_balancer_hint
}
