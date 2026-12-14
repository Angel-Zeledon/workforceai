# Artifacts Storage account and container (mirrors the AWS S3 bucket), plus a
# managed identity federated with the app Kubernetes service account that can
# read and write this one container (mirrors IRSA).
#
# The app reaches object storage through the S3 API only, which Azure Blob
# does not offer. Until a native Blob backend exists the app stores artifacts
# in the S3-compatible store given by var.s3_*; this account is created ready
# for that backend and for tools that use workload identity.

locals {
  storage_account_name = "${local.compact_name}art${local.suffix}"
}

resource "azurerm_storage_account" "artifacts" {
  count = var.create_blob_storage ? 1 : 0

  name                     = local.storage_account_name
  location                 = azurerm_resource_group.this.location
  resource_group_name      = azurerm_resource_group.this.name
  account_kind             = "StorageV2"
  account_tier             = "Standard"
  account_replication_type = length(var.zones) > 1 ? "ZRS" : "LRS"

  min_tls_version                 = "TLS1_2"
  https_traffic_only_enabled      = true
  allow_nested_items_to_be_public = false
  # Entra ID only: no account keys, no SAS signed with them.
  shared_access_key_enabled       = false
  default_to_oauth_authentication = true

  blob_properties {
    versioning_enabled = true

    delete_retention_policy {
      days = var.blob_soft_delete_days
    }

    container_delete_retention_policy {
      days = var.blob_soft_delete_days
    }
  }

  tags = local.tags
}

# Created through Azure Resource Manager (storage_account_id), which works with
# shared keys disabled.
resource "azurerm_storage_container" "artifacts" {
  count = var.create_blob_storage ? 1 : 0

  name                  = "artifacts"
  storage_account_id    = azurerm_storage_account.artifacts[0].id
  container_access_type = "private"
}

resource "azurerm_user_assigned_identity" "app" {
  name                = "${var.name}-app"
  location            = azurerm_resource_group.this.location
  resource_group_name = azurerm_resource_group.this.name
  tags                = local.tags
}

resource "azurerm_federated_identity_credential" "app" {
  name                = "${var.name}-app-k8s"
  resource_group_name = azurerm_resource_group.this.name
  parent_id           = azurerm_user_assigned_identity.app.id
  audience            = ["api://AzureADTokenExchange"]
  issuer              = azurerm_kubernetes_cluster.this.oidc_issuer_url
  subject             = "system:serviceaccount:${var.namespace}:${var.service_account_name}"
}

resource "azurerm_role_assignment" "app_blob" {
  count = var.create_blob_storage ? 1 : 0

  scope                = azurerm_storage_container.artifacts[0].id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azurerm_user_assigned_identity.app.principal_id
}
