# Production-style mymlflow on Azure: VNet, AKS, PostgreSQL flexible server,
# Azure Managed Redis, Storage, workload identity, Key Vault and the Helm
# chart. Works with Terraform >= 1.5 and OpenTofu >= 1.6.
#
# Needs the Azure CLI (az login) and kubelogin on the machine running Terraform.
#
# Two-step first apply (a new cluster does not exist yet when Terraform
# configures the Kubernetes and Helm providers):
#   1. terraform apply -var install_chart=false -var install_ingress_nginx=false
#   2. terraform apply
#
# Artifacts go to an S3-compatible object store (see the module README). Pass
# its keys through the environment, never in a file:
#   export TF_VAR_s3_access_key=... TF_VAR_s3_secret_key=...

terraform {
  required_version = ">= 1.5.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = ">= 4.60, < 5.0"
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

  # Keep the state in an Azure Storage container (create it once, by hand).
  # backend "azurerm" {
  #   resource_group_name  = "terraform-state"
  #   storage_account_name = "mycompanytfstate"
  #   container_name       = "tfstate"
  #   key                  = "mymlflow/production.tfstate"
  #   use_azuread_auth     = true
  # }
}

variable "subscription_id" {
  description = "Azure subscription ID."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
  default     = "westeurope"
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

variable "api_server_authorized_ip_ranges" {
  description = "CIDR blocks allowed to reach the Kubernetes API from the internet."
  type        = list(string)
}

variable "s3_endpoint" {
  description = "Endpoint of the S3-compatible artifact store. Empty = AWS S3."
  type        = string
  default     = ""
}

variable "s3_bucket" {
  description = "Bucket of the S3-compatible artifact store."
  type        = string
}

variable "s3_region" {
  description = "Region of the S3-compatible artifact store."
  type        = string
  default     = "us-east-1"
}

variable "s3_access_key" {
  description = "Access key of the artifact store (set TF_VAR_s3_access_key)."
  type        = string
  default     = ""
  sensitive   = true
}

variable "s3_secret_key" {
  description = "Secret key of the artifact store (set TF_VAR_s3_secret_key)."
  type        = string
  default     = ""
  sensitive   = true
}

provider "azurerm" {
  subscription_id = var.subscription_id
  features {}
}

# kubelogin exchanges the Azure CLI sign-in for a cluster token (Entra ID).
# 6dae42f8-... is the fixed application ID of the AKS Entra server.
provider "kubernetes" {
  host                   = module.mymlflow.cluster_endpoint
  cluster_ca_certificate = base64decode(module.mymlflow.cluster_ca_certificate)

  exec {
    api_version = "client.authentication.k8s.io/v1beta1"
    command     = "kubelogin"
    args        = ["get-token", "--login", "azurecli", "--server-id", "6dae42f8-4368-4678-94ff-3960e28e3630"]
  }
}

provider "helm" {
  kubernetes {
    host                   = module.mymlflow.cluster_endpoint
    cluster_ca_certificate = base64decode(module.mymlflow.cluster_ca_certificate)

    exec {
      api_version = "client.authentication.k8s.io/v1beta1"
      command     = "kubelogin"
      args        = ["get-token", "--login", "azurecli", "--server-id", "6dae42f8-4368-4678-94ff-3960e28e3630"]
    }
  }
}

module "mymlflow" {
  source = "../../modules/azure-aks"

  location = var.location
  name     = "mymlflow"
  domain   = var.domain

  api_server_authorized_ip_ranges = var.api_server_authorized_ip_ranges

  # Production defaults: three zones, zone-redundant database, HA Redis.
  zones                   = ["1", "2", "3"]
  db_high_availability    = true
  redis_high_availability = true

  enable_gpu_node_pool = var.enable_gpu_node_pool
  gpu_worker_enabled   = var.enable_gpu_node_pool

  s3_endpoint   = var.s3_endpoint
  s3_bucket     = var.s3_bucket
  s3_region     = var.s3_region
  s3_access_key = var.s3_access_key
  s3_secret_key = var.s3_secret_key

  install_chart         = var.install_chart
  install_ingress_nginx = var.install_ingress_nginx
  image_tag             = var.image_tag
  api_image_repository  = var.api_image_repository
  web_image_repository  = var.web_image_repository

  tags = {
    Environment = "production"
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
