variable "domain" {
  description = "Public host name of the server (for example mlflow.example.com). DNS must point to the server before HTTPS can be issued."
  type        = string

  validation {
    condition     = can(regex("^([a-z0-9]([a-z0-9-]*[a-z0-9])?\\.)+[a-z]{2,}$", var.domain))
    error_message = "domain must be a valid lowercase host name such as mlflow.example.com."
  }
}

variable "admin_email" {
  description = "Email address of the first administrator account."
  type        = string

  validation {
    condition     = can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", var.admin_email))
    error_message = "admin_email must be a valid email address."
  }
}

variable "acme_email" {
  description = "Contact email for the HTTPS certificate. Empty = use admin_email."
  type        = string
  default     = ""
}

variable "admin_name" {
  description = "Display name of the first administrator."
  type        = string
  default     = "Administrator"
}

variable "workspace_name" {
  description = "Name of the first workspace."
  type        = string
  default     = "Default"
}

variable "install_mode" {
  description = "online = download the installer and pull images from a registry. bundle = install from an air-gapped bundle."
  type        = string
  default     = "online"

  validation {
    condition     = contains(["online", "bundle"], var.install_mode)
    error_message = "install_mode must be online or bundle."
  }
}

variable "installer_url" {
  description = "online mode: URL of the installer archive (.tar.gz) you received with your license. Use a pre-signed URL for private storage."
  type        = string
  default     = ""
}

variable "installer_sha256" {
  description = "online mode: expected SHA-256 of the installer archive. Empty skips the check (not recommended)."
  type        = string
  default     = ""
}

variable "registry" {
  description = "online mode: image registry namespace (HOST/NAMESPACE). Empty = the installer default."
  type        = string
  default     = ""
}

variable "mlflow_version" {
  description = "online mode: release to install. Empty = the VERSION file inside the installer archive."
  type        = string
  default     = ""
}

variable "bundle_url" {
  description = "bundle mode: URL (https, s3-presigned or file path on the image) of the air-gapped bundle mlflow-<version>-<arch>.tar.gz."
  type        = string
  default     = ""
}

variable "bundle_sha256" {
  description = "bundle mode: expected SHA-256 of the bundle. Strongly recommended; the SHA256SUMS file ships next to the bundle."
  type        = string
  default     = ""
}

variable "install_docker" {
  description = "Install Docker Engine and the Compose plugin at first boot. Set false for an image that already has them (required without internet access)."
  type        = bool
  default     = true
}

variable "docker_install_script_url" {
  description = "URL of the Docker convenience install script. Ignored when install_docker is false."
  type        = string
  default     = "https://get.docker.com"
}

variable "install_dir" {
  description = "Directory the installer uses on the server (absolute path)."
  type        = string
  default     = "/opt/mlflow"

  validation {
    condition     = startswith(var.install_dir, "/")
    error_message = "install_dir must be an absolute path."
  }
}

variable "extra_env" {
  description = "Extra advanced settings appended to config.env (KEY = value, for example MLFLOW_SMTP_HOST). Applied after the install with mlflowctl config apply."
  type        = map(string)
  default     = {}

  validation {
    condition = alltrue([
      for k, v in var.extra_env :
      can(regex("^MLFLOW_[A-Z0-9_]+$", k)) && !can(regex("[\r\n]", v))
    ])
    error_message = "extra_env keys must look like MLFLOW_NAME and values must be a single line."
  }
}

variable "enable_daily_backup" {
  description = "Create a daily cron job that runs mlflowctl backup (keeps 7 backups on the server disk)."
  type        = bool
  default     = true
}

variable "extra_packages" {
  description = "Additional OS packages to install with the package manager at first boot."
  type        = list(string)
  default     = []
}
