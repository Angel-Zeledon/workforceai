# One EC2 server running mymlflow with Docker Compose. Works with
# Terraform >= 1.5 and OpenTofu >= 1.6.

terraform {
  required_version = ">= 1.5.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.40, < 7.0"
    }
  }
}

variable "region" {
  description = "AWS region."
  type        = string
  default     = "eu-west-1"
}

variable "domain" {
  description = "Public host name of the server, for example mlflow.example.com."
  type        = string
}

variable "admin_email" {
  description = "Email of the first administrator."
  type        = string
}

variable "install_mode" {
  description = "online or bundle (air-gapped bundle)."
  type        = string
  default     = "online"
}

variable "installer_url" {
  description = "online mode: URL of the installer archive."
  type        = string
  default     = ""
}

variable "installer_sha256" {
  description = "online mode: SHA-256 of the installer archive."
  type        = string
  default     = ""
}

variable "registry" {
  description = "online mode: image registry namespace (HOST/NAMESPACE)."
  type        = string
  default     = ""
}

variable "mlflow_version" {
  description = "online mode: release to install."
  type        = string
  default     = ""
}

variable "bundle_url" {
  description = "bundle mode: URL of the air-gapped bundle."
  type        = string
  default     = ""
}

variable "bundle_sha256" {
  description = "bundle mode: SHA-256 of the bundle."
  type        = string
  default     = ""
}

variable "ssh_cidr_blocks" {
  description = "CIDR blocks allowed to reach SSH. Empty = SSH closed (use SSM)."
  type        = list(string)
  default     = []
}

provider "aws" {
  region = var.region
}

module "mymlflow" {
  source = "../../modules/single-vm/aws"

  name             = "mymlflow"
  domain           = var.domain
  admin_email      = var.admin_email
  install_mode     = var.install_mode
  installer_url    = var.installer_url
  installer_sha256 = var.installer_sha256
  registry         = var.registry
  mlflow_version   = var.mlflow_version
  bundle_url       = var.bundle_url
  bundle_sha256    = var.bundle_sha256
  ssh_cidr_blocks  = var.ssh_cidr_blocks
}

output "public_ip" {
  description = "Public IP address. Create a DNS A record for the domain pointing here."
  value       = module.mymlflow.public_ip
}

output "app_url" {
  description = "Public URL of the app."
  value       = module.mymlflow.app_url
}

output "admin_password_hint" {
  description = "Where to read the one-time administrator password."
  value       = module.mymlflow.admin_password_hint
}
