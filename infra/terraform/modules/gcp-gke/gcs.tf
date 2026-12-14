locals {
  bucket_name = var.bucket_name != "" ? var.bucket_name : "${var.name}-artifacts-${var.project_id}"
}

resource "google_storage_bucket" "artifacts" {
  project       = var.project_id
  name          = local.bucket_name
  location      = upper(var.region)
  force_destroy = var.bucket_force_destroy

  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  versioning {
    enabled = true
  }

  lifecycle_rule {
    condition {
      age = 7
    }
    action {
      type = "AbortIncompleteMultipartUpload"
    }
  }

  dynamic "lifecycle_rule" {
    for_each = var.bucket_noncurrent_version_expiration_days > 0 ? [1] : []
    content {
      condition {
        days_since_noncurrent_time = var.bucket_noncurrent_version_expiration_days
        with_state                 = "ARCHIVED"
      }
      action {
        type = "Delete"
      }
    }
  }

  labels = local.labels
}
