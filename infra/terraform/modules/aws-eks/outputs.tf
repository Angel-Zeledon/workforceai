output "cluster_name" {
  description = "Name of the EKS cluster."
  value       = aws_eks_cluster.this.name
}

output "cluster_endpoint" {
  description = "HTTPS endpoint of the Kubernetes API server."
  value       = aws_eks_cluster.this.endpoint
}

output "cluster_certificate_authority_data" {
  description = "Base64 certificate authority data of the cluster (for kubeconfig and provider configuration)."
  value       = aws_eks_cluster.this.certificate_authority[0].data
}

output "cluster_oidc_provider_arn" {
  description = "ARN of the cluster OIDC provider used for IRSA."
  value       = aws_iam_openid_connect_provider.this.arn
}

output "node_security_group_id" {
  description = "Security group of the worker nodes (the only source allowed to reach RDS and Redis)."
  value       = local.node_security_group_id
}

output "vpc_id" {
  description = "ID of the VPC."
  value       = aws_vpc.this.id
}

output "private_subnet_ids" {
  description = "IDs of the private subnets (nodes, RDS, Redis)."
  value       = aws_subnet.private[*].id
}

output "public_subnet_ids" {
  description = "IDs of the public subnets (load balancers, NAT gateways)."
  value       = aws_subnet.public[*].id
}

output "kubeconfig_command" {
  description = "Command that writes the kubeconfig entry for this cluster."
  value       = "aws eks update-kubeconfig --region ${data.aws_region.current.name} --name ${aws_eks_cluster.this.name}"
}

output "db_endpoint" {
  description = "Host name of the RDS PostgreSQL instance (private)."
  value       = aws_db_instance.this.address
}

output "db_instance_identifier" {
  description = "Identifier of the RDS instance (use it for snapshots and restores)."
  value       = aws_db_instance.this.identifier
}

output "redis_endpoint" {
  description = "Primary endpoint of the ElastiCache Redis replication group (private)."
  value       = aws_elasticache_replication_group.this.primary_endpoint_address
}

output "artifacts_bucket" {
  description = "Name of the S3 artifacts bucket."
  value       = aws_s3_bucket.artifacts.bucket
}

output "app_role_arn" {
  description = "ARN of the IAM role bound to the app service account (IRSA)."
  value       = aws_iam_role.app.arn
}

output "app_secret_arn" {
  description = "ARN of the Secrets Manager secret holding jwt-secret and secrets-key. Back up secrets-key outside AWS."
  value       = aws_secretsmanager_secret.app.arn
}

output "database_secret_arn" {
  description = "ARN of the Secrets Manager secret holding the database credentials and URL."
  value       = aws_secretsmanager_secret.database.arn
}

output "redis_secret_arn" {
  description = "ARN of the Secrets Manager secret holding the Redis auth token and URL."
  value       = aws_secretsmanager_secret.redis.arn
}

output "app_url" {
  description = "Public URL of the app once DNS points to the ingress load balancer."
  value       = "https://${var.domain}"
}

output "ingress_load_balancer_hint" {
  description = "Command that prints the load balancer host name to use as the DNS CNAME target for the domain."
  value       = "kubectl -n ingress-nginx get svc ingress-nginx-controller -o jsonpath='{.status.loadBalancer.ingress[0].hostname}'"
}
