terraform {
  required_version = ">= 1.6"
  required_providers {
    aws    = { source = "hashicorp/aws", version = ">= 5.60" }
    random = { source = "hashicorp/random", version = ">= 3.6" }
  }
  # Recommended: remote state with locking. Create the bucket/table once, then uncomment.
  # backend "s3" {
  #   bucket         = "copperleaf-tfstate-<account-id>"
  #   key            = "planner/terraform.tfstate"
  #   region         = "us-east-1"
  #   dynamodb_table = "copperleaf-tf-locks"
  #   encrypt        = true
  # }
}

provider "aws" {
  region = var.region
  default_tags { tags = { Project = var.project, ManagedBy = "terraform", Environment = var.environment } }
}

data "aws_availability_zones" "available" { state = "available" }
data "aws_caller_identity" "current" {}

locals {
  name = "${var.project}-${var.environment}"
  azs  = slice(data.aws_availability_zones.available.names, 0, var.az_count)
}
