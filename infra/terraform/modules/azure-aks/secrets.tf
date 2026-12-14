# ---------------------------------------------------------------- application secrets

resource "random_password" "jwt" {
  length  = 64
  special = false
}

# 32 random bytes as URL-safe base64: the format of a Fernet key.
resource "random_id" "secrets_key" {
  byte_length = 32
}

locals {
  jwt_secret  = random_password.jwt.result
  secrets_key = "${random_id.secrets_key.b64_url}=" # URL-safe base64 with padding (44 chars)

  database_url = "postgresql+psycopg://${var.db_username}:${random_password.db.result}@${azurerm_postgresql_flexible_server.this.fqdn}:5432/${var.db_name}?sslmode=require"
  redis_url    = "rediss://:${azurerm_managed_redis.this.default_database[0].primary_access_key}@${azurerm_managed_redis.this.hostname}:${azurerm_managed_redis.this.default_database[0].port}/0"

  key_vault_name = "${local.compact_name}-kv-${local.suffix}"

  key_vault_names = ["app", "database", "redis"]

  key_vault_entries = {
    app = jsonencode({
      "jwt-secret"  = local.jwt_secret
      "secrets-key" = local.secrets_key
    })
    database = jsonencode({
      username = var.db_username
      password = random_password.db.result
      host     = azurerm_postgresql_flexible_server.this.fqdn
      port     = 5432
      dbname   = var.db_name
      url      = local.database_url
    })
    redis = jsonencode({
      access_key = azurerm_managed_redis.this.default_database[0].primary_access_key
      host       = azurerm_managed_redis.this.hostname
      port       = azurerm_managed_redis.this.default_database[0].port
      url        = local.redis_url
    })
  }
}

# Copies in Key Vault (the AWS module uses Secrets Manager): the source of
# truth for recovery and for anything outside the cluster.
resource "azurerm_key_vault" "this" {
  name                = local.key_vault_name
  location            = azurerm_resource_group.this.location
  resource_group_name = azurerm_resource_group.this.name
  tenant_id           = data.azurerm_client_config.current.tenant_id
  sku_name            = "standard"

  purge_protection_enabled   = var.key_vault_purge_protection
  soft_delete_retention_days = var.key_vault_soft_delete_days

  tags = local.tags
}

# Access policy (not RBAC) so Terraform can write secrets right away, without
# waiting for a role assignment to propagate.
resource "azurerm_key_vault_access_policy" "terraform" {
  key_vault_id = azurerm_key_vault.this.id
  tenant_id    = data.azurerm_client_config.current.tenant_id
  object_id    = data.azurerm_client_config.current.object_id

  secret_permissions = ["Get", "List", "Set", "Delete", "Recover", "Purge"]
}

resource "azurerm_key_vault_secret" "this" {
  for_each = toset(local.key_vault_names)

  name         = "${var.name}-${each.key}"
  key_vault_id = azurerm_key_vault.this.id
  value        = local.key_vault_entries[each.key]
  content_type = "application/json"
  tags         = local.tags

  depends_on = [azurerm_key_vault_access_policy.terraform]
}
