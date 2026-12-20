variable "project" {
  type    = string
  default = "copperleaf"
}
variable "environment" {
  type    = string
  default = "prod"
}
variable "region" {
  type    = string
  default = "us-east-1"
}
variable "az_count" {
  description = "Availability zones to spread across (2 minimum for redundancy)"
  type        = number
  default     = 2
  validation {
    condition     = var.az_count >= 2
    error_message = "Use at least 2 availability zones for failover."
  }
}
variable "vpc_cidr" {
  type    = string
  default = "10.20.0.0/16"
}
variable "single_nat_gateway" {
  description = "true = one NAT gateway (cheaper, single point of failure for outbound traffic); false = one per AZ"
  type        = bool
  default     = false
}
variable "db_instance_class" {
  type    = string
  default = "db.t4g.medium"
}
variable "db_allocated_storage" {
  type    = number
  default = 50
}
variable "db_deletion_protection" {
  description = "Keep on in normal use. destroy_aws.sh turns it off just before removing everything."
  type        = bool
  default     = true
}
variable "db_backup_retention_days" {
  type    = number
  default = 7
}
variable "create_read_replica" {
  type    = bool
  default = true
}
variable "backend_image_tag" {
  description = "Tag of the backend image pushed to ECR"
  type        = string
  default     = "latest"
}
variable "backend_cpu" {
  type    = number
  default = 1024
}
variable "backend_memory" {
  type    = number
  default = 2048
}
variable "backend_desired_count" {
  description = "Running backend tasks (2+ so one can fail or be replaced without downtime)"
  type        = number
  default     = 2
}
variable "backend_max_count" {
  type    = number
  default = 6
}
variable "certificate_arn" {
  description = "ACM certificate for the ALB (HTTPS between CloudFront and the ALB). Empty = HTTP only."
  type        = string
  default     = ""
}
variable "alarm_email" {
  description = "Email for CloudWatch alarm notifications (empty = no subscription)"
  type        = string
  default     = ""
}
variable "admin_email" {
  description = "Email of the first admin account (password is generated and stored in Secrets Manager)"
  type        = string
  default     = "admin@example.com"
}
variable "anthropic_model" {
  type    = string
  default = "claude-sonnet-5-5"
}
variable "forecast_schedule" {
  description = "When the weekly forecast job runs (EventBridge cron, UTC). Default: Saturday 06:00."
  type        = string
  default     = "cron(0 6 ? * SAT *)"
}
