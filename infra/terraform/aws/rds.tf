# PostgreSQL 16 on RDS.
#  - Multi-AZ: a synchronous standby in a second AZ. If the primary or its AZ fails, RDS promotes the
#    standby automatically (typically 1-2 minutes) and the same endpoint DNS name points to it.
#  - Read replica in another AZ: serves dashboard reads; the app falls back to the primary if it is down.
#  - Automated backups with point-in-time restore, encryption at rest, TLS required.
resource "aws_db_subnet_group" "main" {
  name       = local.name
  subnet_ids = aws_subnet.db[*].id
}

resource "aws_db_parameter_group" "pg16" {
  name   = "${local.name}-pg16"
  family = "postgres16"
  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }
  parameter {
    name  = "log_min_duration_statement"
    value = "1000"
  }
}

resource "random_password" "db" {
  length  = 32
  special = false
}

resource "aws_db_instance" "primary" {
  identifier                   = "${local.name}-db"
  engine                       = "postgres"
  engine_version               = "16"
  instance_class               = var.db_instance_class
  allocated_storage            = var.db_allocated_storage
  max_allocated_storage        = var.db_allocated_storage * 4
  storage_type                 = "gp3"
  storage_encrypted            = true
  db_name                      = "copperleaf"
  username                     = "copperleaf_admin"
  password                     = random_password.db.result
  db_subnet_group_name         = aws_db_subnet_group.main.name
  vpc_security_group_ids       = [aws_security_group.db.id]
  parameter_group_name         = aws_db_parameter_group.pg16.name
  multi_az                     = true
  backup_retention_period      = var.db_backup_retention_days
  backup_window                = "07:00-08:00"
  maintenance_window           = "sun:08:30-sun:09:30"
  auto_minor_version_upgrade   = true
  deletion_protection          = var.db_deletion_protection
  skip_final_snapshot          = false
  final_snapshot_identifier    = "${local.name}-db-final"
  copy_tags_to_snapshot        = true
  performance_insights_enabled = true
  monitoring_interval          = 60
  monitoring_role_arn          = aws_iam_role.rds_monitoring.arn
  publicly_accessible          = false
}

resource "aws_db_instance" "replica" {
  count                        = var.create_read_replica ? 1 : 0
  identifier                   = "${local.name}-db-replica"
  replicate_source_db          = aws_db_instance.primary.identifier
  instance_class               = var.db_instance_class
  storage_encrypted            = true
  vpc_security_group_ids       = [aws_security_group.db.id]
  parameter_group_name         = aws_db_parameter_group.pg16.name
  availability_zone            = local.azs[1]
  auto_minor_version_upgrade   = true
  performance_insights_enabled = true
  skip_final_snapshot          = true
  publicly_accessible          = false
}

resource "aws_iam_role" "rds_monitoring" {
  name = "${local.name}-rds-monitoring"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "monitoring.rds.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy_attachment" "rds_monitoring" {
  role       = aws_iam_role.rds_monitoring.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonRDSEnhancedMonitoringRole"
}
