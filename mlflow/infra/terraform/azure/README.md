# `infra/terraform/azure`

The Azure modules live in `../modules/`:

- `../modules/azure-aks` - production on AKS: VNet, cluster with Entra ID and workload identity and an optional GPU pool, PostgreSQL flexible server (private access), Azure Managed Redis (private endpoint), a Storage account, Key Vault and the Helm chart (`infra/helm/pycaret`). Artifacts go to an S3-compatible object store you provide, because the app does not read Azure Blob yet. Complete call: `../examples/azure-aks-production`.
- `../modules/single-vm` - renders cloud-init user-data (`user_data_base64`) you can pass as `custom_data` to an `azurerm_linux_virtual_machine`.

Not built yet: a ready-made Azure VM wrapper around `single-vm` (like `../modules/single-vm/aws`), and a native Azure Blob storage backend in the app.
