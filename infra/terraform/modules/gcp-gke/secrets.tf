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

  db_host      = google_sql_database_instance.this.private_ip_address
  database_url = "postgresql+psycopg://${var.db_username}:${random_password.db.result}@${local.db_host}:5432/${var.db_name}?sslmode=require"

  # Memorystore's TLS certificate is signed by a per-instance CA the chart
  # cannot mount, hence ssl_cert_reqs=none (encrypted, not verified).
  redis_url = var.redis_transit_encryption ? "rediss://:${google_redis_instance.this.auth_string}@${google_redis_instance.this.host}:${google_redis_instance.this.port}/0?ssl_cert_reqs=none" : "redis://:${google_redis_instance.this.auth_string}@${google_redis_instance.this.host}:${google_redis_instance.this.port}/0"

  secret_manager_names = ["app", "database", "redis", "storage"]

  secret_manager_entries = {
    app = jsonencode({
      "jwt-secret"  = local.jwt_secret
      "secrets-key" = local.secrets_key
    })
    database = jsonencode({
      username = var.db_username
      password = random_password.db.result
      host     = local.db_host
      port     = 5432
      dbname   = var.db_name
      url      = local.database_url
    })
    redis = jsonencode({
      auth_string = google_redis_instance.this.auth_string
      host        = google_redis_instance.this.host
      port        = google_redis_instance.this.port
      url         = local.redis_url
    })
    storage = jsonencode({
      endpoint   = "https://storage.googleapis.com"
      bucket     = google_storage_bucket.artifacts.name
      access_key = google_storage_hmac_key.app.access_id
      secret_key = google_storage_hmac_key.app.secret
    })
  }
}

# Copies in Secret Manager (the AWS module uses Secrets Manager): the source
# of truth for recovery and for anything outside the cluster.
resource "google_secret_manager_secret" "this" {
  for_each = toset(local.secret_manager_names)

  project   = var.project_id
  secret_id = "${var.name}-${each.key}"
  labels    = local.labels

  replication {
    auto {}
  }

  depends_on = [google_project_service.this]
}

resource "google_secret_manager_secret_version" "this" {
  for_each = toset(local.secret_manager_names)

  secret      = google_secret_manager_secret.this[each.key].id
  secret_data = local.secret_manager_entries[each.key]
}
