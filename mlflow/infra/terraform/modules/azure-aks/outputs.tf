output "resource_group_name" {
  description = "Name of the resource group holding every resource."
  value       = azurerm_resource_group.this.name
}

output "cluster_name" {
  description = "Name of the AKS cluster."
  value       = azurerm_kubernetes_cluster.this.name
}

output "cluster_endpoint" {
  description = "HTTPS endpoint of the Kubernetes API server."
  value       = "https://${azurerm_kubernetes_cluster.this.fqdn}:443"
}

output "cluster_ca_certificate" {
  description = "Base64 certificate authority data of the cluster (for kubeconfig and provider configuration)."
  value       = azurerm_kubernetes_cluster.this.kube_config[0].cluster_ca_certificate
  sensitive   = true
}

output "oidc_issuer_url" {
  description = "OIDC issuer of the cluster (workload identity federation)."
  value       = azurerm_kubernetes_cluster.this.oidc_issuer_url
}

output "vnet_id" {
  description = "ID of the virtual network."
  value       = azurerm_virtual_network.this.id
}

output "nodes_subnet_id" {
  description = "ID of the node subnet (the only source allowed to reach PostgreSQL and Redis)."
  value       = azurerm_subnet.nodes.id
}

output "kubeconfig_command" {
  description = "Commands that write the kubeconfig entry for this cluster (Entra ID sign-in through kubelogin)."
  value       = "az aks get-credentials --resource-group ${azurerm_resource_group.this.name} --name ${azurerm_kubernetes_cluster.this.name} && kubelogin convert-kubeconfig -l azurecli"
}

output "db_fqdn" {
  description = "Private host name of the PostgreSQL flexible server."
  value       = azurerm_postgresql_flexible_server.this.fqdn
}

output "db_server_name" {
  description = "Name of the PostgreSQL flexible server (use it for backups and restores)."
  value       = azurerm_postgresql_flexible_server.this.name
}

output "redis_hostname" {
  description = "Host name of Azure Managed Redis (resolves to the private endpoint inside the virtual network)."
  value       = azurerm_managed_redis.this.hostname
}

output "storage_account_name" {
  description = "Name of the artifacts Storage account (empty when create_blob_storage is false)."
  value       = var.create_blob_storage ? azurerm_storage_account.artifacts[0].name : ""
}

output "app_identity_client_id" {
  description = "Client ID of the app managed identity federated with the app Kubernetes service account."
  value       = azurerm_user_assigned_identity.app.client_id
}

output "key_vault_name" {
  description = "Key Vault holding the app keys, database and Redis credentials. Back up secrets-key outside Azure."
  value       = azurerm_key_vault.this.name
}

output "app_url" {
  description = "Public URL of the app once DNS points to the ingress load balancer."
  value       = "https://${var.domain}"
}

output "ingress_load_balancer_hint" {
  description = "Command that prints the load balancer IP to use as the DNS A record for the domain."
  value       = "kubectl -n ingress-nginx get svc ingress-nginx-controller -o jsonpath='{.status.loadBalancer.ingress[0].ip}'"
}
