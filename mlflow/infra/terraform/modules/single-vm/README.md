# Module `single-vm`

Cloud-agnostic. It renders the cloud-init user-data that turns a fresh Linux server (Ubuntu or Debian family) into a running mymlflow: it installs Docker and runs the mymlflow installer, online or from an air-gapped bundle. It creates no cloud resources and needs no provider. Works with Terraform >= 1.5 and OpenTofu >= 1.6.

Use the output with any cloud's instance resource, or use the ready AWS wrapper in `aws/`.

```hcl
module "userdata" {
  source = "../../modules/single-vm"

  domain           = "mlflow.example.com"
  admin_email      = "admin@example.com"
  installer_url    = "https://downloads.example.com/mlflow-installer-1.0.0.tar.gz"
  installer_sha256 = "<sha256>"
  mlflow_version   = "1.0.0"
}

# For example on Azure or GCP: custom_data = module.userdata.user_data_base64
```

## Inputs

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `domain` | string | required | Public host name (DNS must point to the server) |
| `admin_email` | string | required | First administrator |
| `acme_email` | string | `""` | Certificate contact (empty = admin email) |
| `admin_name` / `workspace_name` | string | `Administrator` / `Default` | First account and workspace names |
| `install_mode` | string | `online` | `online` or `bundle` |
| `installer_url` / `installer_sha256` | string | `""` | online: installer archive and checksum |
| `registry` / `mlflow_version` | string | `""` | online: registry namespace and release |
| `bundle_url` / `bundle_sha256` | string | `""` | bundle: air-gapped bundle and checksum (URL or absolute file path on the image) |
| `install_docker` | bool | `true` | Install Docker at first boot (set false for images that have it) |
| `docker_install_script_url` | string | `https://get.docker.com` | Docker install script |
| `install_dir` | string | `/opt/mlflow` | Install directory |
| `extra_env` | map(string) | `{}` | Extra `MLFLOW_*` settings appended to `config.env` |
| `enable_daily_backup` | bool | `true` | Daily `mlflowctl backup` cron job |
| `extra_packages` | list(string) | `[]` | Extra OS packages |

## Outputs

`user_data` and `user_data_base64` (sensitive), `app_url`, `install_dir`.

## Notes

- The one-time administrator password is printed by the installer into `/var/log/mymlflow-bootstrap.log` (mode 0600). Read it with `sudo cat`, change it, then delete the log.
- Air-gapped servers cannot run the Docker install script: use an image with Docker and the Compose plugin and set `install_docker = false`. See `infra/install/README.md`.
- Pass the installer and bundle through pre-signed URLs. Do not put registry passwords in user-data (it is readable from the instance metadata); log in to a private registry by hand or bake the credentials into the image.
- The architecture of the bundle must match the server (amd64 or arm64).
