output "user_data" {
  description = "Cloud-init user-data (plain text, #cloud-config). Pass it to the instance of any cloud; most providers want it base64-encoded, use user_data_base64."
  value       = local.user_data
  sensitive   = true
}

output "user_data_base64" {
  description = "The same user-data, base64-encoded (for providers such as Azure that require it)."
  value       = base64encode(local.user_data)
  sensitive   = true
}

output "app_url" {
  description = "Public URL of the app once DNS points to the server."
  value       = "https://${var.domain}"
}

output "install_dir" {
  description = "Directory of the install on the server."
  value       = var.install_dir
}
