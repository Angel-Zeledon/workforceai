# App identity. Mirrors the AWS IRSA role: one Google service account with
# read/write on the one bucket only, bound to the app Kubernetes service
# account through Workload Identity.
#
# The app talks to object storage through the S3 API. Cloud Storage offers it
# (XML API, https://storage.googleapis.com) only with HMAC keys, so an HMAC key
# of the same service account is also created and handed to the pods as a
# Secret. Workload Identity stays bound for Google client libraries and a
# future native Cloud Storage backend.

resource "google_service_account" "app" {
  project      = var.project_id
  account_id   = "${var.name}-app"
  display_name = "mymlflow app (${var.name}): artifacts bucket"

  depends_on = [google_project_service.this]
}

resource "google_storage_bucket_iam_member" "app" {
  bucket = google_storage_bucket.artifacts.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.app.email}"
}

# Bucket metadata read (location, versioning) needed by S3 clients' bucket checks.
resource "google_storage_bucket_iam_member" "app_bucket_reader" {
  bucket = google_storage_bucket.artifacts.name
  role   = "roles/storage.legacyBucketReader"
  member = "serviceAccount:${google_service_account.app.email}"
}

resource "google_service_account_iam_member" "app_workload_identity" {
  service_account_id = google_service_account.app.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "serviceAccount:${var.project_id}.svc.id.goog[${var.namespace}/${var.service_account_name}]"

  # The workload identity pool exists once the cluster does.
  depends_on = [google_container_cluster.this]
}

resource "google_storage_hmac_key" "app" {
  project               = var.project_id
  service_account_email = google_service_account.app.email
}
