output "instance_id" {
  description = "ID of the EC2 instance."
  value       = aws_instance.this.id
}

output "public_ip" {
  description = "Public IP address of the server. Point the DNS record of the domain to it."
  value       = var.allocate_elastic_ip ? aws_eip.this[0].public_ip : aws_instance.this.public_ip
}

output "security_group_id" {
  description = "ID of the security group of the server."
  value       = aws_security_group.this.id
}

output "app_url" {
  description = "Public URL of the app once DNS points to the server."
  value       = "https://${var.domain}"
}

output "ssm_session_command" {
  description = "Command that opens a shell on the server through SSM Session Manager (no SSH needed)."
  value       = "aws ssm start-session --target ${aws_instance.this.id}"
}

output "admin_password_hint" {
  description = "Where to read the one-time administrator password after the first boot."
  value       = "sudo cat /var/log/mymlflow-bootstrap.log   (then delete the log; the password is shown only once)"
}
