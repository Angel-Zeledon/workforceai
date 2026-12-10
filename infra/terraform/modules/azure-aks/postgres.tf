# URL-safe password: it ends up inside a connection URL.
resource "random_password" "db" {
  length  = 32
  special = false
}

resource "azurerm_private_dns_zone" "postgres" {
  name                = "${var.name}.private.postgres.database.azure.com"
  resource_group_name = azurerm_resource_group.this.name
  tags                = local.tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "postgres" {
  name                  = "${var.name}-postgres"
  resource_group_name   = azurerm_resource_group.this.name
  private_dns_zone_name = azurerm_private_dns_zone.postgres.name
  virtual_network_id    = azurerm_virtual_network.this.id
  registration_enabled  = false
  tags                  = local.tags
}

# Private access only (delegated subnet + private DNS zone). TLS is enforced
# by the server (require_secure_transport is on by default).
resource "azurerm_postgresql_flexible_server" "this" {
  name                = "${var.name}-postgres-${local.suffix}"
  location            = azurerm_resource_group.this.location
  resource_group_name = azurerm_resource_group.this.name
  version             = var.db_version
  sku_name            = var.db_sku_name

  delegated_subnet_id           = azurerm_subnet.db.id
  private_dns_zone_id           = azurerm_private_dns_zone.postgres.id
  public_network_access_enabled = false

  administrator_login    = var.db_username
  administrator_password = random_password.db.result

  storage_mb        = var.db_storage_mb
  auto_grow_enabled = true

  backup_retention_days        = var.db_backup_retention_days
  geo_redundant_backup_enabled = var.db_geo_redundant_backup

  zone = length(var.zones) > 0 ? var.zones[0] : null

  dynamic "high_availability" {
    for_each = var.db_high_availability ? [1] : []
    content {
      mode                      = length(var.zones) > 1 ? "ZoneRedundant" : "SameZone"
      standby_availability_zone = length(var.zones) > 1 ? var.zones[1] : null
    }
  }

  maintenance_window {
    day_of_week  = 0
    start_hour   = 4
    start_minute = 0
  }

  tags = local.tags

  # Azure may swap primary and standby zones after a failover.
  lifecycle {
    ignore_changes = [zone, high_availability[0].standby_availability_zone]
  }

  depends_on = [
    azurerm_private_dns_zone_virtual_network_link.postgres,
    azurerm_subnet_network_security_group_association.db,
  ]
}

resource "azurerm_postgresql_flexible_server_database" "app" {
  name      = var.db_name
  server_id = azurerm_postgresql_flexible_server.this.id
  charset   = "UTF8"
  collation = "en_US.utf8"
}

# Deletion protection (Azure has no flag on the server itself).
resource "azurerm_management_lock" "db" {
  count = var.db_deletion_protection ? 1 : 0

  name       = "${var.name}-postgres-no-delete"
  scope      = azurerm_postgresql_flexible_server.this.id
  lock_level = "CanNotDelete"
  notes      = "mymlflow database. Set db_deletion_protection = false and apply before destroying."
}
