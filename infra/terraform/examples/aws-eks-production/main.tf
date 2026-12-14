# Production-style mymlflow on AWS: VPC, EKS, RDS, ElastiCache, S3, IRSA and the
# Helm chart. Works with Terraform >= 1.5 and OpenTofu >= 1.6.
#
# Two-step first apply (a new cluster does not exist yet when Terraform
# configures the Kubernetes and Helm providers):
#   1. terraform apply -var install_chart=false -var install_ingress_nginx=false
#   2. terraform apply

terraform {
  required_version = ">= 1.5.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.40, < 7.0"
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

  # Keep the state in S3 with a DynamoDB lock table (create both once, by hand).
  # backend "s3" {
  #   bucket         = "my-company-terraform-state"
  #   key            = "mymlflow/production/terraform.tfstate"
  #   region         = "eu-west-1"
  #   dynamodb_table = "terraform-locks"
  #   encrypt        = true
  # }
}

variable "region" {
  description = "AWS region."
  type        = string
  default     = "eu-west-1"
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

variable "enable_gpu_node_group" {
  description = "Create a GPU node group and enable the GPU worker."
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

variable "cluster_endpoint_public_access_cidrs" {
  description = "CIDR blocks allowed to reach the Kubernetes API from the internet."
  type        = list(string)
}

provider "aws" {
  region = var.region
}

provider "kubernetes" {
  host                   = module.mymlflow.cluster_endpoint
  cluster_ca_certificate = base64decode(module.mymlflow.cluster_certificate_authority_data)

  exec {
    api_version = "client.authentication.k8s.io/v1beta1"
    command     = "aws"
    args        = ["eks", "get-token", "--cluster-name", module.mymlflow.cluster_name, "--region", var.region]
  }
}

provider "helm" {
  kubernetes {
    host                   = module.mymlflow.cluster_endpoint
    cluster_ca_certificate = base64decode(module.mymlflow.cluster_certificate_authority_data)

    exec {
      api_version = "client.authentication.k8s.io/v1beta1"
      command     = "aws"
      args        = ["eks", "get-token", "--cluster-name", module.mymlflow.cluster_name, "--region", var.region]
    }
  }
}

module "mymlflow" {
  source = "../../modules/aws-eks"

  name   = "mymlflow"
  domain = var.domain

  cluster_endpoint_public_access_cidrs = var.cluster_endpoint_public_access_cidrs

  # Production defaults: three zones, one NAT per zone, Multi-AZ database.
  az_count           = 3
  single_nat_gateway = false
  db_multi_az        = true

  enable_gpu_node_group = var.enable_gpu_node_group
  gpu_worker_enabled    = var.enable_gpu_node_group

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
  description = "Command that prints the load balancer host name for the DNS record."
  value       = module.mymlflow.ingress_load_balancer_hint
}
