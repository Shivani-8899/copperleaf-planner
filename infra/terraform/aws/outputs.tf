output "app_url" {
  description = "Open this in a browser"
  value       = "https://${aws_cloudfront_distribution.web.domain_name}"
}
output "ecr_repository_url" { value = aws_ecr_repository.backend.repository_url }
output "web_bucket" { value = aws_s3_bucket.web.bucket }
output "cloudfront_distribution_id" { value = aws_cloudfront_distribution.web.id }
output "db_primary_endpoint" { value = aws_db_instance.primary.address }
output "db_replica_endpoint" { value = var.create_read_replica ? aws_db_instance.replica[0].address : "" }
output "ecs_cluster" { value = aws_ecs_cluster.main.name }
output "app_subnets" { value = aws_subnet.app[*].id }
output "app_security_group" { value = aws_security_group.app.id }
output "admin_password_secret" {
  description = "First admin password is stored here (key ADMIN_PASSWORD)"
  value       = aws_secretsmanager_secret.app.name
}
