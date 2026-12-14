output "cluster_name" {
  description = "Name of the GKE cluster."
  value       = google_container_cluster.this.name
}

output "cluster_location" {
  description = "Region of the GKE cluster."
  value       = google_container_cluster.this.location
}

output "cluster_endpoint" {
  description = "HTTPS endpoint of the Kubernetes API server."
  value       = "https://${google_container_cluster.this.endpoint}"
}

output "cluster_ca_certificate" {
  description = "Base64 certificate authority data of the cluster (for kubeconfig and provider configuration)."
  value       = google_container_cluster.this.master_auth[0].cluster_ca_certificate
}

output "workload_identity_pool" {
  description = "Workload Identity pool of the cluster."
  value       = "${var.project_id}.svc.id.goog"
}

output "network_id" {
  description = "ID of the VPC network."
  value       = google_compute_network.this.id
}

output "subnet_id" {
  description = "ID of the node subnet (with the pods and services secondary ranges)."
  value       = google_compute_subnetwork.nodes.id
}

output "kubeconfig_command" {
  description = "Command that writes the kubeconfig entry for this cluster."
  value       = "gcloud container clusters get-credentials ${google_container_cluster.this.name} --region ${var.region} --project ${var.project_id}"
}

output "db_private_ip" {
  description = "Private IP of the Cloud SQL PostgreSQL instance."
  value       = google_sql_database_instance.this.private_ip_address
}

output "db_instance_name" {
  description = "Name of the Cloud SQL instance (use it for backups and restores)."
  value       = google_sql_database_instance.this.name
}

output "redis_host" {
  description = "Private IP of the Memorystore Redis instance."
  value       = google_redis_instance.this.host
}

output "artifacts_bucket" {
  description = "Name of the Cloud Storage artifacts bucket."
  value       = google_storage_bucket.artifacts.name
}

output "app_service_account_email" {
  description = "Google service account bound to the app Kubernetes service account (Workload Identity) and owner of the HMAC key."
  value       = google_service_account.app.email
}

output "secret_manager_secret_ids" {
  description = "Secret Manager secrets holding the app keys, database, Redis and storage credentials. Back up secrets-key outside Google Cloud."
  value       = { for k, s in google_secret_manager_secret.this : k => s.id }
}

output "app_url" {
  description = "Public URL of the app once DNS points to the ingress load balancer."
  value       = "https://${var.domain}"
}

output "ingress_load_balancer_hint" {
  description = "Command that prints the load balancer IP to use as the DNS A record for the domain."
  value       = "kubectl -n ingress-nginx get svc ingress-nginx-controller -o jsonpath='{.status.loadBalancer.ingress[0].ip}'"
}
