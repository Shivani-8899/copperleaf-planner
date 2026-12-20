# All secrets live in Secrets Manager and are injected into the containers at start. None are in code or images.
resource "random_password" "jwt" {
  length  = 64
  special = false
}

resource "random_password" "admin" {
  length           = 20
  special          = true
  override_special = "-_!"
}

locals {
  db_writer_url = "postgresql+psycopg://${aws_db_instance.primary.username}:${random_password.db.result}@${aws_db_instance.primary.address}:5432/copperleaf?sslmode=require"
  db_reader_url = var.create_read_replica ? "postgresql+psycopg://${aws_db_instance.primary.username}:${random_password.db.result}@${aws_db_instance.replica[0].address}:5432/copperleaf?sslmode=require" : ""
}

resource "aws_secretsmanager_secret" "app" {
  name                    = "${local.name}/app"
  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret_version" "app" {
  secret_id = aws_secretsmanager_secret.app.id
  secret_string = jsonencode({
    DATABASE_URL      = local.db_writer_url
    DATABASE_READ_URL = local.db_reader_url
    JWT_SECRET        = random_password.jwt.result
    ADMIN_PASSWORD    = random_password.admin.result
  })
}

# The Claude API key is added by hand after apply (console or CLI), so it never appears in Terraform state.
resource "aws_secretsmanager_secret" "anthropic" {
  name                    = "${local.name}/anthropic-api-key"
  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret_version" "anthropic_placeholder" {
  secret_id     = aws_secretsmanager_secret.anthropic.id
  secret_string = "" # empty = template summaries; replace with the real key outside Terraform
  lifecycle { ignore_changes = [secret_string] }
}
