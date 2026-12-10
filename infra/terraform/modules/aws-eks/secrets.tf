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

  database_url = "postgresql+psycopg://${var.db_username}:${random_password.db.result}@${aws_db_instance.this.address}:${aws_db_instance.this.port}/${var.db_name}"
  redis_url    = "rediss://:${random_password.redis.result}@${aws_elasticache_replication_group.this.primary_endpoint_address}:6379/0"
}

resource "aws_secretsmanager_secret" "app" {
  name                    = "${var.name}/app"
  description             = "mymlflow application secrets (jwt-secret, secrets-key). Back up secrets-key: without it stored secrets cannot be decrypted."
  kms_key_id              = aws_kms_key.data.arn
  recovery_window_in_days = var.secrets_recovery_window_days

  tags = local.tags
}

resource "aws_secretsmanager_secret_version" "app" {
  secret_id = aws_secretsmanager_secret.app.id
  secret_string = jsonencode({
    "jwt-secret"  = local.jwt_secret
    "secrets-key" = local.secrets_key
  })
}

resource "aws_secretsmanager_secret" "database" {
  name                    = "${var.name}/database"
  description             = "mymlflow RDS connection details"
  kms_key_id              = aws_kms_key.data.arn
  recovery_window_in_days = var.secrets_recovery_window_days

  tags = local.tags
}

resource "aws_secretsmanager_secret_version" "database" {
  secret_id = aws_secretsmanager_secret.database.id
  secret_string = jsonencode({
    username = var.db_username
    password = random_password.db.result
    host     = aws_db_instance.this.address
    port     = aws_db_instance.this.port
    dbname   = var.db_name
    url      = local.database_url
  })
}

resource "aws_secretsmanager_secret" "redis" {
  name                    = "${var.name}/redis"
  description             = "mymlflow ElastiCache connection details"
  kms_key_id              = aws_kms_key.data.arn
  recovery_window_in_days = var.secrets_recovery_window_days

  tags = local.tags
}

resource "aws_secretsmanager_secret_version" "redis" {
  secret_id = aws_secretsmanager_secret.redis.id
  secret_string = jsonencode({
    auth_token = random_password.redis.result
    host       = aws_elasticache_replication_group.this.primary_endpoint_address
    port       = 6379
    url        = local.redis_url
  })
}
