variable "name" {
  description = "Name prefix for every resource."
  type        = string
  default     = "mymlflow"
}

variable "tags" {
  description = "Extra tags applied to every taggable resource."
  type        = map(string)
  default     = {}
}

variable "domain" {
  description = "Public host name of the server (for example mlflow.example.com)."
  type        = string
}

variable "admin_email" {
  description = "Email address of the first administrator account."
  type        = string
}

variable "acme_email" {
  description = "Contact email for the HTTPS certificate. Empty = admin_email."
  type        = string
  default     = ""
}

variable "install_mode" {
  description = "online = download the installer and pull images; bundle = air-gapped bundle."
  type        = string
  default     = "online"
}

variable "installer_url" {
  description = "online mode: URL of the installer archive (.tar.gz)."
  type        = string
  default     = ""
}

variable "installer_sha256" {
  description = "online mode: SHA-256 of the installer archive."
  type        = string
  default     = ""
}

variable "registry" {
  description = "online mode: image registry namespace (HOST/NAMESPACE). Empty = installer default."
  type        = string
  default     = ""
}

variable "mlflow_version" {
  description = "online mode: release to install. Empty = VERSION file of the installer."
  type        = string
  default     = ""
}

variable "bundle_url" {
  description = "bundle mode: URL of the air-gapped bundle (.tar.gz)."
  type        = string
  default     = ""
}

variable "bundle_sha256" {
  description = "bundle mode: SHA-256 of the bundle."
  type        = string
  default     = ""
}

variable "install_docker" {
  description = "Install Docker at first boot. Set false for an AMI that already has Docker and the Compose plugin."
  type        = bool
  default     = true
}

variable "extra_env" {
  description = "Extra advanced settings appended to config.env (for example MLFLOW_SMTP_HOST)."
  type        = map(string)
  default     = {}
}

variable "subnet_id" {
  description = "Public subnet for the instance. Empty = a subnet of the default VPC."
  type        = string
  default     = ""
}

variable "vpc_id" {
  description = "VPC of subnet_id. Empty = the default VPC."
  type        = string
  default     = ""
}

variable "ami_id" {
  description = "AMI to use. Empty = latest Ubuntu 24.04 LTS from Canonical for the chosen architecture."
  type        = string
  default     = ""
}

variable "instance_type" {
  description = "EC2 instance type. At least 4 vCPU and 16 GB of memory are advised."
  type        = string
  default     = "m6i.xlarge"
}

variable "architecture" {
  description = "CPU architecture of the instance: x86_64 or arm64. Must match the installer or bundle."
  type        = string
  default     = "x86_64"

  validation {
    condition     = contains(["x86_64", "arm64"], var.architecture)
    error_message = "architecture must be x86_64 or arm64."
  }
}

variable "root_volume_size_gb" {
  description = "Size of the encrypted root EBS volume in GB. It holds the database, artifacts and local backups, so size it for your data."
  type        = number
  default     = 200
}

variable "key_name" {
  description = "Name of an EC2 key pair for SSH. Empty = no key (use SSM Session Manager)."
  type        = string
  default     = ""
}

variable "ssh_cidr_blocks" {
  description = "CIDR blocks allowed to reach SSH (port 22). Empty list = SSH closed."
  type        = list(string)
  default     = []
}

variable "https_cidr_blocks" {
  description = "CIDR blocks allowed to reach HTTP and HTTPS (ports 80 and 443)."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "allocate_elastic_ip" {
  description = "Attach a fixed public address (Elastic IP). Strongly advised so DNS keeps working after a restart."
  type        = bool
  default     = true
}

variable "termination_protection" {
  description = "Block accidental termination of the instance."
  type        = bool
  default     = true
}
