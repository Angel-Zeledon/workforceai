locals {
  cluster_name = "${var.name}-aks"
}

# Control plane identity, created first so it can be granted rights on the
# virtual network before the cluster exists.
resource "azurerm_user_assigned_identity" "cluster" {
  name                = "${local.cluster_name}-control-plane"
  location            = azurerm_resource_group.this.location
  resource_group_name = azurerm_resource_group.this.name
  tags                = local.tags
}

resource "azurerm_role_assignment" "cluster_network" {
  scope                = azurerm_virtual_network.this.id
  role_definition_name = "Network Contributor"
  principal_id         = azurerm_user_assigned_identity.cluster.principal_id
}

resource "azurerm_kubernetes_cluster" "this" {
  name                = local.cluster_name
  location            = azurerm_resource_group.this.location
  resource_group_name = azurerm_resource_group.this.name
  dns_prefix          = var.name
  node_resource_group = "${local.resource_group_name}-nodes"

  kubernetes_version        = var.kubernetes_version != "" ? var.kubernetes_version : null
  automatic_upgrade_channel = var.automatic_upgrade_channel == "none" ? null : var.automatic_upgrade_channel
  node_os_upgrade_channel   = "NodeImage"
  sku_tier                  = var.aks_sku_tier

  # Workload identity: pods exchange their service account token for an
  # Entra token of a federated managed identity.
  oidc_issuer_enabled       = true
  workload_identity_enabled = true

  # Entra ID sign-in with Azure RBAC; no static admin credentials.
  local_account_disabled            = true
  role_based_access_control_enabled = true
  azure_active_directory_role_based_access_control {
    azure_rbac_enabled = true
    tenant_id          = data.azurerm_client_config.current.tenant_id
  }

  dynamic "api_server_access_profile" {
    for_each = length(var.api_server_authorized_ip_ranges) > 0 ? [1] : []
    content {
      authorized_ip_ranges = var.api_server_authorized_ip_ranges
    }
  }

  default_node_pool {
    name                        = "cpu"
    temporary_name_for_rotation = "cputmp"
    vm_size                     = var.cpu_node_vm_size
    vnet_subnet_id              = azurerm_subnet.nodes.id
    zones                       = length(var.zones) > 0 ? var.zones : null
    os_sku                      = "AzureLinux"
    os_disk_size_gb             = var.node_disk_size_gb

    auto_scaling_enabled = true
    node_count           = var.cpu_node_count
    min_count            = var.cpu_node_min_count
    max_count            = var.cpu_node_max_count

    node_labels = {
      "mymlflow.io/pool" = "cpu"
    }

    upgrade_settings {
      max_surge = "33%"
    }

    tags = local.tags
  }

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.cluster.id]
  }

  # Nodes have no public IPs; pods use the overlay range. Cilium enforces
  # Kubernetes NetworkPolicy (chart networkPolicy.enabled).
  network_profile {
    network_plugin      = "azure"
    network_plugin_mode = "overlay"
    network_data_plane  = "cilium"
    network_policy      = "cilium"
    pod_cidr            = var.pod_cidr
    service_cidr        = var.service_cidr
    dns_service_ip      = var.dns_service_ip
    load_balancer_sku   = "standard"
    outbound_type       = "loadBalancer"
  }

  tags = local.tags

  lifecycle {
    ignore_changes = [default_node_pool[0].node_count]
  }

  depends_on = [azurerm_role_assignment.cluster_network]
}

# Cluster admins: the identity running Terraform (it installs the chart) and
# the extra object IDs.
resource "azurerm_role_assignment" "cluster_admin" {
  for_each = toset(concat([data.azurerm_client_config.current.object_id], var.cluster_admin_object_ids))

  scope                = azurerm_kubernetes_cluster.this.id
  role_definition_name = "Azure Kubernetes Service RBAC Cluster Admin"
  principal_id         = each.value
}

resource "azurerm_kubernetes_cluster_node_pool" "gpu" {
  count = var.enable_gpu_node_pool ? 1 : 0

  name                  = "gpu"
  kubernetes_cluster_id = azurerm_kubernetes_cluster.this.id
  vm_size               = var.gpu_node_vm_size
  vnet_subnet_id        = azurerm_subnet.nodes.id
  zones                 = length(var.gpu_node_zones) > 0 ? var.gpu_node_zones : null
  os_sku                = "Ubuntu"
  os_disk_size_gb       = var.node_disk_size_gb
  mode                  = "User"

  # AKS installs the NVIDIA driver; the device plugin comes from helm.tf.
  gpu_driver = "Install"

  auto_scaling_enabled = true
  node_count           = var.gpu_node_min_count
  min_count            = var.gpu_node_min_count
  max_count            = var.gpu_node_max_count

  node_labels = {
    "mymlflow.io/pool" = "gpu"
  }

  # Same taint as the AWS module; the chart's gpu block tolerates it.
  node_taints = ["nvidia.com/gpu=present:NoSchedule"]

  tags = local.tags

  lifecycle {
    ignore_changes = [node_count]
  }
}
