locals {
  cluster_name = "${var.name}-gke"
}

# ---------------------------------------------------------------- encryption key for Kubernetes secrets

# Key rings cannot be deleted in Google Cloud, so the name carries a random
# suffix: destroying and recreating the stack does not collide.
resource "random_id" "kms_suffix" {
  count = var.gke_secrets_encryption ? 1 : 0

  byte_length = 3
}

resource "google_kms_key_ring" "gke" {
  count = var.gke_secrets_encryption ? 1 : 0

  project  = var.project_id
  name     = "${local.cluster_name}-${random_id.kms_suffix[0].hex}"
  location = var.region

  depends_on = [google_project_service.this]
}

resource "google_kms_crypto_key" "gke" {
  count = var.gke_secrets_encryption ? 1 : 0

  name            = "${local.cluster_name}-secrets"
  key_ring        = google_kms_key_ring.gke[0].id
  rotation_period = "7776000s" # 90 days
  labels          = local.labels
}

resource "google_kms_crypto_key_iam_member" "gke" {
  count = var.gke_secrets_encryption ? 1 : 0

  crypto_key_id = google_kms_crypto_key.gke[0].id
  role          = "roles/cloudkms.cryptoKeyEncrypterDecrypter"
  member        = "serviceAccount:service-${data.google_project.this.number}@container-engine-robot.iam.gserviceaccount.com"
}

# ---------------------------------------------------------------- node identity (least privilege, not the default compute account)

resource "google_service_account" "nodes" {
  project      = var.project_id
  account_id   = "${var.name}-nodes"
  display_name = "mymlflow GKE nodes (${var.name})"

  depends_on = [google_project_service.this]
}

resource "google_project_iam_member" "nodes" {
  for_each = toset([
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter",
    "roles/monitoring.viewer",
    "roles/stackdriver.resourceMetadata.writer",
    "roles/artifactregistry.reader",
  ])

  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.nodes.email}"
}

# ---------------------------------------------------------------- cluster

resource "google_container_cluster" "this" {
  project  = var.project_id
  name     = local.cluster_name
  location = var.region

  network    = google_compute_network.this.id
  subnetwork = google_compute_subnetwork.nodes.id

  # Node pools are managed below; the default pool is removed right away.
  remove_default_node_pool = true
  initial_node_count       = 1

  deletion_protection = var.cluster_deletion_protection
  min_master_version  = var.kubernetes_version != "" ? var.kubernetes_version : null

  release_channel {
    channel = var.release_channel
  }

  networking_mode = "VPC_NATIVE"
  ip_allocation_policy {
    cluster_secondary_range_name  = "pods"
    services_secondary_range_name = "services"
  }

  # Dataplane V2 enforces Kubernetes NetworkPolicy (chart networkPolicy.enabled).
  datapath_provider = "ADVANCED_DATAPATH"

  private_cluster_config {
    enable_private_nodes    = true
    enable_private_endpoint = !var.cluster_endpoint_public_access
    master_ipv4_cidr_block  = var.master_ipv4_cidr_block
  }

  master_authorized_networks_config {
    dynamic "cidr_blocks" {
      for_each = var.master_authorized_cidrs
      content {
        cidr_block   = cidr_blocks.value
        display_name = "authorized-${cidr_blocks.key}"
      }
    }
  }

  workload_identity_config {
    workload_pool = "${var.project_id}.svc.id.goog"
  }

  dynamic "database_encryption" {
    for_each = var.gke_secrets_encryption ? [1] : []
    content {
      state    = "ENCRYPTED"
      key_name = google_kms_crypto_key.gke[0].id
    }
  }

  # The temporary default pool also uses the dedicated node identity.
  node_config {
    service_account = google_service_account.nodes.email
    oauth_scopes    = ["https://www.googleapis.com/auth/cloud-platform"]
  }

  resource_labels = local.labels

  lifecycle {
    ignore_changes = [node_config]
  }

  depends_on = [
    google_project_service.this,
    google_kms_crypto_key_iam_member.gke,
    google_project_iam_member.nodes,
  ]
}

resource "google_project_iam_member" "cluster_admin" {
  for_each = toset(var.cluster_admin_members)

  project = var.project_id
  role    = "roles/container.admin"
  member  = each.value
}

# ---------------------------------------------------------------- node pools

resource "google_container_node_pool" "cpu" {
  project  = var.project_id
  name     = "${var.name}-cpu"
  cluster  = google_container_cluster.this.id
  location = var.region

  initial_node_count = var.cpu_node_count_per_zone

  autoscaling {
    total_min_node_count = var.cpu_node_min_total
    total_max_node_count = var.cpu_node_max_total
    location_policy      = "BALANCED"
  }

  management {
    auto_repair  = true
    auto_upgrade = true
  }

  upgrade_settings {
    max_surge       = 1
    max_unavailable = 0
  }

  node_config {
    machine_type    = var.cpu_machine_type
    disk_size_gb    = var.node_disk_size_gb
    disk_type       = "pd-balanced"
    image_type      = "COS_CONTAINERD"
    service_account = google_service_account.nodes.email
    oauth_scopes    = ["https://www.googleapis.com/auth/cloud-platform"]

    labels = merge(local.labels, {
      "mymlflow.io/pool" = "cpu"
    })

    metadata = {
      disable-legacy-endpoints = "true"
    }

    workload_metadata_config {
      mode = "GKE_METADATA"
    }

    shielded_instance_config {
      enable_secure_boot          = true
      enable_integrity_monitoring = true
    }
  }

  lifecycle {
    ignore_changes = [initial_node_count]
  }
}

resource "google_container_node_pool" "gpu" {
  count = var.enable_gpu_node_pool ? 1 : 0

  project        = var.project_id
  name           = "${var.name}-gpu"
  cluster        = google_container_cluster.this.id
  location       = var.region
  node_locations = length(var.gpu_node_locations) > 0 ? var.gpu_node_locations : null

  initial_node_count = 0

  autoscaling {
    total_min_node_count = var.gpu_node_min_total
    total_max_node_count = var.gpu_node_max_total
    location_policy      = "ANY"
  }

  management {
    auto_repair  = true
    auto_upgrade = true
  }

  node_config {
    machine_type    = var.gpu_machine_type
    disk_size_gb    = var.node_disk_size_gb
    disk_type       = "pd-balanced"
    image_type      = "COS_CONTAINERD"
    service_account = google_service_account.nodes.email
    oauth_scopes    = ["https://www.googleapis.com/auth/cloud-platform"]

    # GKE installs the NVIDIA driver and device plugin on these nodes.
    guest_accelerator {
      type  = var.gpu_accelerator_type
      count = var.gpu_accelerator_count

      gpu_driver_installation_config {
        gpu_driver_version = "DEFAULT"
      }
    }

    labels = merge(local.labels, {
      "mymlflow.io/pool" = "gpu"
    })

    # Same taint as the AWS module; the chart's gpuWorker tolerates it.
    taint {
      key    = "nvidia.com/gpu"
      value  = "present"
      effect = "NO_SCHEDULE"
    }

    metadata = {
      disable-legacy-endpoints = "true"
    }

    workload_metadata_config {
      mode = "GKE_METADATA"
    }

    shielded_instance_config {
      enable_secure_boot          = true
      enable_integrity_monitoring = true
    }
  }

  lifecycle {
    ignore_changes = [initial_node_count]
  }
}
