locals {
  acme_email = var.acme_email != "" ? var.acme_email : var.admin_email

  bootstrap_script = templatefile("${path.module}/bootstrap.sh.tftpl", {
    install_mode              = var.install_mode
    install_dir               = var.install_dir
    install_docker            = var.install_docker
    docker_install_script_url = var.docker_install_script_url
    installer_url             = var.installer_url
    installer_sha256          = var.installer_sha256
    bundle_url                = var.bundle_url
    bundle_sha256             = var.bundle_sha256
    registry                  = var.registry
    mlflow_version            = var.mlflow_version
    domain                    = var.domain
    admin_email               = var.admin_email
    acme_email                = local.acme_email
    admin_name                = var.admin_name
    workspace_name            = var.workspace_name
    extra_env                 = var.extra_env
    enable_daily_backup       = var.enable_daily_backup
  })

  user_data = templatefile("${path.module}/cloud-init.yaml.tftpl", {
    bootstrap_script_b64 = base64encode(local.bootstrap_script)
    extra_packages       = var.extra_packages
  })
}

check "install_source" {
  assert {
    condition     = var.install_mode == "bundle" ? var.bundle_url != "" : var.installer_url != ""
    error_message = "Set bundle_url when install_mode is bundle, or installer_url when install_mode is online."
  }
}
