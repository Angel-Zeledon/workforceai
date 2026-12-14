# Kubernetes objects and the Helm release. The kubernetes and helm providers
# are configured by the caller (see examples/azure-aks-production) from the
# cluster outputs of this module.

locals {
  chart_path = var.chart_path != "" ? var.chart_path : "${path.module}/../../../helm/pycaret"

  postgres_secret_name = "${var.release_name}-postgres"
  redis_secret_name    = "${var.release_name}-redis"
  app_secret_name      = "${var.release_name}-app"
  s3_secret_name       = "${var.release_name}-s3"

  # Whether static S3 keys were given (only the fact, not the values, is public).
  s3_static_keys = nonsensitive(var.s3_access_key != "" && var.s3_secret_key != "")

  gpu_toleration = {
    key      = "nvidia.com/gpu"
    operator = "Equal"
    value    = "present"
    effect   = "NoSchedule"
  }

  # Values that wire the managed Azure services into the chart. Every key
  # must exist in infra/helm/pycaret/values.yaml: Helm silently ignores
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
      # The app's artifact store: any S3-compatible service (see README).
      externalS3 = merge(
        {
          endpoint = var.s3_endpoint
          bucket   = var.s3_bucket
          region   = var.s3_region
        },
        local.s3_static_keys ? {
          existingSecret = local.s3_secret_name
          accessKeyKey   = "accessKey"
          secretKeyKey   = "secretKey"
        } : {},
      )

      # Workload identity: the service account is federated with the app
      # managed identity. Pods also need the label
      # azure.workload.identity/use=true to receive a token, which the chart
      # cannot set yet (no podLabels value); nothing in the app needs the
      # token today.
      serviceAccount = {
        create = true
        name   = var.service_account_name
        annotations = {
          "azure.workload.identity/client-id" = azurerm_user_assigned_identity.app.client_id
        }
      }

      secrets = {
        existingSecret = local.app_secret_name
      }
      api = {
        jwtSecretRef     = { name = local.app_secret_name, key = "jwt-secret" }
        encryptionKeyRef = { name = local.app_secret_name, key = "secrets-key" }
        image            = { for k, v in { repository = var.api_image_repository } : k => v if v != "" }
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

      # Azure Managed Redis listens on 10000, not 6379: keep the egress
      # allow-list right for when networkPolicy.enabled is turned on.
      networkPolicy = {
        egress = {
          allowedPorts = [443, 5432, 10000]
        }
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

  depends_on = [azurerm_kubernetes_cluster.this, azurerm_role_assignment.cluster_admin]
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
  count = var.install_chart && local.s3_static_keys ? 1 : 0

  metadata {
    name      = local.s3_secret_name
    namespace = kubernetes_namespace.app[0].metadata[0].name
  }

  data = {
    accessKey = var.s3_access_key
    secretKey = var.s3_secret_key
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

  # The Azure load balancer probes the controller's health endpoint.
  values = [yamlencode({
    controller = {
      service = {
        externalTrafficPolicy = "Local"
        annotations = {
          "service.beta.kubernetes.io/azure-load-balancer-health-probe-request-path" = "/healthz"
        }
      }
    }
  })]

  depends_on = [azurerm_kubernetes_cluster.this, azurerm_role_assignment.cluster_admin]
}

resource "helm_release" "nvidia_device_plugin" {
  count = var.enable_gpu_node_pool && var.install_nvidia_device_plugin ? 1 : 0

  name       = "nvidia-device-plugin"
  namespace  = "kube-system"
  repository = "https://nvidia.github.io/k8s-device-plugin"
  chart      = "nvidia-device-plugin"
  version    = "0.16.2"

  values = [yamlencode({
    tolerations = [local.gpu_toleration]
    nodeSelector = {
      "mymlflow.io/pool" = "gpu"
    }
  })]

  depends_on = [azurerm_kubernetes_cluster_node_pool.gpu]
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
    precondition {
      condition     = var.s3_bucket != ""
      error_message = "s3_bucket is required to install the chart: the app stores artifacts in an S3-compatible object store (see the module README)."
    }
  }

  depends_on = [
    kubernetes_secret.app,
    kubernetes_secret.postgres,
    kubernetes_secret.redis,
    kubernetes_secret.s3,
    helm_release.ingress_nginx,
    azurerm_federated_identity_credential.app,
    azurerm_postgresql_flexible_server_database.app,
    azurerm_private_endpoint.redis,
  ]
}
