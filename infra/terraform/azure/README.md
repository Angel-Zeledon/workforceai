# `infra/terraform/azure`

Not built yet. To run mymlflow on Azure today, use the Helm chart (`infra/helm/pycaret`) on AKS with Azure Database for PostgreSQL, Azure Cache for Redis and an S3-compatible object store, or the Docker installer (`infra/install`) on a virtual machine.
The `modules/single-vm` module renders cloud-init user-data (`user_data_base64`) you can pass as `custom_data` to an `azurerm_linux_virtual_machine`.
