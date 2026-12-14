# Module `single-vm/aws`

One EC2 server running mymlflow with Docker Compose: instance, encrypted EBS root volume, security group, instance profile for SSM Session Manager and an Elastic IP. It uses `../` (the cloud-init renderer). Works with Terraform >= 1.5 and OpenTofu >= 1.6.

By default it uses the default VPC and the latest Ubuntu 24.04 LTS image; pass `vpc_id`, `subnet_id` and `ami_id` to override. Ports 80 and 443 are open to `https_cidr_blocks`; SSH is closed unless you set `ssh_cidr_blocks` (use SSM instead).

See `../../../examples/single-vm-aws` for a complete call.

## Inputs

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `name`, `tags` | string, map | `mymlflow`, `{}` | Name prefix, extra tags |
| `domain`, `admin_email`, `acme_email` | string | required, required, `""` | Same as the `single-vm` module |
| `install_mode`, `installer_url`, `installer_sha256`, `registry`, `mlflow_version` | string | online defaults | Online install |
| `bundle_url`, `bundle_sha256` | string | `""` | Air-gapped install |
| `install_docker` | bool | `true` | Install Docker at first boot |
| `extra_env` | map(string) | `{}` | Extra `MLFLOW_*` settings |
| `vpc_id`, `subnet_id`, `ami_id` | string | `""` | Placement and image (empty = default VPC / Ubuntu 24.04) |
| `instance_type` | string | `m6i.xlarge` | 4 vCPU and 16 GB or more advised |
| `architecture` | string | `x86_64` | `x86_64` or `arm64` (must match the installer or bundle) |
| `root_volume_size_gb` | number | `200` | Encrypted root volume |
| `key_name` | string | `""` | EC2 key pair (empty = SSM only) |
| `ssh_cidr_blocks` | list(string) | `[]` | Who can use SSH |
| `https_cidr_blocks` | list(string) | `["0.0.0.0/0"]` | Who can reach 80 and 443 |
| `allocate_elastic_ip` | bool | `true` | Fixed public address |
| `termination_protection` | bool | `true` | Block accidental termination |

## Outputs

`instance_id`, `public_ip` (create the DNS A record for the domain), `security_group_id`, `app_url`, `ssm_session_command`, `admin_password_hint`.

## Notes

- user-data runs once at first boot; later changes to it are ignored (`ignore_changes`). Upgrade with `mlflowctl upgrade` on the server.
- Backups are written on the server disk. Copy them off the server or take EBS snapshots (for example with AWS Backup).
- Before `terraform destroy`, set `termination_protection = false` and apply.
