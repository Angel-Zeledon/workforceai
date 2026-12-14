# Kubernetes objects and the Helm release. The kubernetes and helm providers
# are configured by the caller (see examples/gcp-gke-production) from the
# cluster outputs of this module.

locals {
  chart_path = var.chart_path != "" ? var.chart_path : "${path.module}/../../../helm/pycaret"

  postgres_secret_name = "${var.release_name}-postgres"
  redis_secret_name    = "${var.release_name}-redis"
  app_secret_name      = "${var.release_name}-app"
  s3_secret_name       = "${var.release_name}-s3"

  gpu_toleration = {
    key      = "nvidia.com/gpu"
    operator = "Equal"
    value    = "present"
    effect   = "NoSchedule"
  }

  # Values that wire the managed Google Cloud services into the chart. Every
  # key must exist in infra/helm/pycaret/values.yaml: Helm silently ignores
  # unknown keys. Override or extend with var.extra_helm_values.
  chart_values = merge(
    {
      global = merge(
        { domain = var.domain },
        { for k, v in { imageTag = var.image_tag } : k => v if v != "" },
      )

      # Managed services replace the in-cluster ones.
      postgres = { enabled = false }
      redis    = { enabled = false }
      minio    = { enabled = false }

      externalPostgres = {
        existingSecret = local.postgres_secret_name
        key            = "url"
      }
      externalRedis = {
        existingSecret = local.redis_secret_name
        key            = "url"
      }
      # Cloud Storage through its S3-compatible XML API with an HMAC key.
      externalS3 = {
        endpoint       = "https://storage.googleapis.com"
        bucket         = google_storage_bucket.artifacts.name
        region         = "auto"
        existingSecret = local.s3_secret_name
        accessKeyKey   = "accessKey"
        secretKeyKey   = "secretKey"
      }

      # Workload Identity: the Kubernetes service account acts as the app
      # Google service account.
      serviceAccount = {
        create = true
        name   = var.service_account_name
        annotations = {
          "iam.gke.io/gcp-service-account" = google_service_account.app.email
        }
      }

      secrets = {
        existingSecret = local.app_secret_name
      }
      api = {
        jwtSecretRef     = { name = local.app_secret_name, key = "jwt-secret" }
        encryptionKeyRef = { name = local.app_secret_name, key = "secrets-key" }
        image            = { for k, v in { repository = var.api_image_repository } : k => v if v != "" }
        # Merged into the chart's api.env map (every server process). Recent
        # S3 clients send checksum headers by default that Cloud Storage's
        # XML API rejects; only send them where the API requires them.
        env = {
          AWS_REQUEST_CHECKSUM_CALCULATION = "when_required"
          AWS_RESPONSE_CHECKSUM_VALIDATION = "when_required"
        }
        autoscaling = {
          enabled     = var.api_autoscaling_enabled
          minReplicas = var.api_min_replicas
          maxReplicas = var.api_max_replicas
        }
      }
      worker = {
        image = { for k, v in { repository = var.api_image_repository } : k => v if v != "" }
        autoscaling = {
          enabled     = var.worker_autoscaling_enabled
          minReplicas = var.worker_min_replicas
          maxReplicas = var.worker_max_replicas
        }
      }

      # Dedicated single-replica scheduler; the chart then sets
      # PYCARET_SCHEDULER_ENABLED=false on the API pods.
      scheduler  = { enabled = var.scheduler_enabled }
      migrations = { enabled = var.migrations_enabled }
      web = {
        image = { for k, v in { repository = var.web_image_repository } : k => v if v != "" }
      }

      ingress = {
        enabled   = true
        className = "nginx"
        hostname  = var.domain
      }
    },
    { for k, v in {
      gpu = {
        nodeSelector = { "mymlflow.io/pool" = "gpu" }
        tolerations  = [local.gpu_toleration]
        worker       = { enabled = true }
      }
    } : k => v if var.gpu_worker_enabled },
  )
}

resource "kubernetes_namespace" "app" {
  count = var.install_chart ? 1 : 0

  metadata {
    name = var.namespace
  }

  depends_on = [google_container_node_pool.cpu]
}

resource "kubernetes_secret" "app" {
  count = var.install_chart ? 1 : 0

  metadata {
    name      = local.app_secret_name
    namespace = kubernetes_namespace.app[0].metadata[0].name
  }

  data = {
    "jwt-secret"  = local.jwt_secret
    "secrets-key" = local.secrets_key
  }
}

resource "kubernetes_secret" "postgres" {
  count = var.install_chart ? 1 : 0

  metadata {
    name      = local.postgres_secret_name
    namespace = kubernetes_namespace.app[0].metadata[0].name
  }

  data = {
    url = local.database_url
  }
}

resource "kubernetes_secret" "redis" {
  count = var.install_chart ? 1 : 0

  metadata {
    name      = local.redis_secret_name
    namespace = kubernetes_namespace.app[0].metadata[0].name
  }

  data = {
    url = local.redis_url
  }
}

resource "kubernetes_secret" "s3" {
  count = var.install_chart ? 1 : 0

  metadata {
    name      = local.s3_secret_name
    namespace = kubernetes_namespace.app[0].metadata[0].name
  }

  data = {
    accessKey = google_storage_hmac_key.app.access_id
    secretKey = google_storage_hmac_key.app.secret
  }
}

resource "helm_release" "ingress_nginx" {
  count = var.install_ingress_nginx ? 1 : 0

  name             = "ingress-nginx"
  namespace        = "ingress-nginx"
  create_namespace = true
  repository       = "https://kubernetes.github.io/ingress-nginx"
  chart            = "ingress-nginx"
  version          = "4.11.3"

  # External passthrough network load balancer; keeps client source IPs.
  values = [yamlencode({
    controller = {
      service = {
        externalTrafficPolicy = "Local"
      }
    }
  })]

  depends_on = [google_container_node_pool.cpu]
}

resource "helm_release" "mymlflow" {
  count = var.install_chart ? 1 : 0

  name      = var.release_name
  namespace = kubernetes_namespace.app[0].metadata[0].name
  chart     = local.chart_path

  timeout = 900
  atomic  = true

  values = [
    yamlencode(local.chart_values),
    yamlencode(var.extra_helm_values),
  ]

  lifecycle {
    precondition {
      condition     = !var.gpu_worker_enabled || var.enable_gpu_node_pool
      error_message = "gpu_worker_enabled requires enable_gpu_node_pool = true."
    }
  }

  depends_on = [
    kubernetes_secret.app,
    kubernetes_secret.postgres,
    kubernetes_secret.redis,
    kubernetes_secret.s3,
    helm_release.ingress_nginx,
    google_storage_bucket_iam_member.app,
    google_storage_bucket_iam_member.app_bucket_reader,
    google_service_account_iam_member.app_workload_identity,
    google_sql_database.app,
    google_sql_user.app,
    google_redis_instance.this,
  ]
}
