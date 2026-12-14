# Kubernetes objects and the Helm release. The kubernetes and helm providers
# are configured by the caller (see examples/aws-eks-production) from the
# cluster outputs of this module.

locals {
  chart_path = var.chart_path != "" ? var.chart_path : "${path.module}/../../../helm/pycaret"

  postgres_secret_name = "${var.release_name}-postgres"
  redis_secret_name    = "${var.release_name}-redis"
  app_secret_name      = "${var.release_name}-app"

  gpu_toleration = {
    key      = "nvidia.com/gpu"
    operator = "Equal"
    value    = "present"
    effect   = "NoSchedule"
  }

  # Values that wire the managed AWS services into the chart. Every key must
  # exist in infra/helm/pycaret/values.yaml: Helm silently ignores unknown
  # keys, so a typo here is not an error, it is a setting that never applies.
  # Override or extend with var.extra_helm_values.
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
      externalS3 = {
        endpoint = "https://s3.${data.aws_region.current.name}.amazonaws.com"
        bucket   = aws_s3_bucket.artifacts.bucket
        region   = data.aws_region.current.name
      }

      # S3 access through IRSA: no access keys anywhere.
      serviceAccount = {
        create = true
        name   = var.service_account_name
        annotations = {
          "eks.amazonaws.com/role-arn" = aws_iam_role.app.arn
        }
      }

      secrets = {
        existingSecret = local.app_secret_name
      }
      # The per-key refs are only read when secrets.existingSecret is empty;
      # they point at the same Secret so both chart code paths agree.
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

  depends_on = [aws_eks_node_group.cpu, aws_eks_addon.core]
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

resource "helm_release" "ingress_nginx" {
  count = var.install_ingress_nginx ? 1 : 0

  name             = "ingress-nginx"
  namespace        = "ingress-nginx"
  create_namespace = true
  repository       = "https://kubernetes.github.io/ingress-nginx"
  chart            = "ingress-nginx"
  version          = "4.11.3"

  values = [yamlencode({
    controller = {
      service = {
        annotations = {
          "service.beta.kubernetes.io/aws-load-balancer-type"            = "nlb"
          "service.beta.kubernetes.io/aws-load-balancer-scheme"          = "internet-facing"
          "service.beta.kubernetes.io/aws-load-balancer-nlb-target-type" = "ip"
        }
      }
    }
  })]

  depends_on = [aws_eks_node_group.cpu, aws_eks_addon.core]
}

resource "helm_release" "metrics_server" {
  count = var.install_metrics_server ? 1 : 0

  name       = "metrics-server"
  namespace  = "kube-system"
  repository = "https://kubernetes-sigs.github.io/metrics-server"
  chart      = "metrics-server"
  version    = "3.12.2"

  depends_on = [aws_eks_node_group.cpu, aws_eks_addon.core]
}

resource "helm_release" "nvidia_device_plugin" {
  count = var.enable_gpu_node_group && var.install_nvidia_device_plugin ? 1 : 0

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

  depends_on = [aws_eks_node_group.gpu]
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
      condition     = !var.gpu_worker_enabled || var.enable_gpu_node_group
      error_message = "gpu_worker_enabled requires enable_gpu_node_group = true."
    }
  }

  depends_on = [
    kubernetes_secret.app,
    kubernetes_secret.postgres,
    kubernetes_secret.redis,
    helm_release.ingress_nginx,
    helm_release.metrics_server,
    aws_iam_role_policy.app_s3,
    aws_db_instance.this,
    aws_elasticache_replication_group.this,
  ]
}
