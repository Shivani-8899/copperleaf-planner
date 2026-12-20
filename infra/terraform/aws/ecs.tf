# Backend API on ECS Fargate: 2+ tasks spread across the app subnets in different AZs behind the ALB.
# Failed tasks are replaced automatically; deployments roll forward only if new tasks pass health checks.
resource "aws_ecs_cluster" "main" {
  name = local.name
  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

resource "aws_cloudwatch_log_group" "backend" {
  name              = "/ecs/${local.name}/backend"
  retention_in_days = 30
}

locals {
  image = "${aws_ecr_repository.backend.repository_url}:${var.backend_image_tag}"
  container_secrets = [
    for k in ["DATABASE_URL", "DATABASE_READ_URL", "JWT_SECRET", "ADMIN_PASSWORD"] :
    { name = k, valueFrom = "${aws_secretsmanager_secret.app.arn}:${k}::" }
  ]
  container_env = [
    { name = "ENVIRONMENT", value = var.environment },
    { name = "ADMIN_EMAIL", value = var.admin_email },
    { name = "ANTHROPIC_MODEL", value = var.anthropic_model },
    { name = "CORS_ORIGINS", value = "https://${aws_cloudfront_distribution.web.domain_name}" },
    { name = "LOG_LEVEL", value = "INFO" },
  ]
}

resource "aws_ecs_task_definition" "backend" {
  family                   = "${local.name}-backend"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.backend_cpu
  memory                   = var.backend_memory
  execution_role_arn       = aws_iam_role.task_execution.arn
  task_role_arn            = aws_iam_role.task.arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }
  container_definitions = jsonencode([{
    name         = "backend"
    image        = local.image
    essential    = true
    portMappings = [{ containerPort = 8000, protocol = "tcp" }]
    environment  = local.container_env
    secrets = concat(local.container_secrets,
    [{ name = "ANTHROPIC_API_KEY", valueFrom = aws_secretsmanager_secret.anthropic.arn }])
    healthCheck = {
      command     = ["CMD-SHELL", "python -c \"import urllib.request,sys;sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health/live').status==200 else 1)\""]
      interval    = 15
      timeout     = 5
      retries     = 3
      startPeriod = 30
    }
    logConfiguration = {
      logDriver = "awslogs"
      options = { "awslogs-group" = aws_cloudwatch_log_group.backend.name, "awslogs-region" = var.region,
      "awslogs-stream-prefix" = "backend" }
    }
  }])
}

resource "aws_ecs_service" "backend" {
  name                               = "backend"
  cluster                            = aws_ecs_cluster.main.id
  task_definition                    = aws_ecs_task_definition.backend.arn
  desired_count                      = var.backend_desired_count
  launch_type                        = "FARGATE"
  deployment_minimum_healthy_percent = 100
  deployment_maximum_percent         = 200
  health_check_grace_period_seconds  = 60
  enable_execute_command             = false
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
  network_configuration {
    subnets          = aws_subnet.app[*].id # Fargate spreads tasks across these AZs
    security_groups  = [aws_security_group.app.id]
    assign_public_ip = false
  }
  load_balancer {
    target_group_arn = aws_lb_target_group.backend.arn
    container_name   = "backend"
    container_port   = 8000
  }
  depends_on = [aws_lb_listener.http]
  lifecycle { ignore_changes = [desired_count] } # managed by autoscaling
}

resource "aws_appautoscaling_target" "backend" {
  service_namespace  = "ecs"
  resource_id        = "service/${aws_ecs_cluster.main.name}/${aws_ecs_service.backend.name}"
  scalable_dimension = "ecs:service:DesiredCount"
  min_capacity       = var.backend_desired_count
  max_capacity       = var.backend_max_count
}

resource "aws_appautoscaling_policy" "cpu" {
  name               = "${local.name}-cpu"
  service_namespace  = aws_appautoscaling_target.backend.service_namespace
  resource_id        = aws_appautoscaling_target.backend.resource_id
  scalable_dimension = aws_appautoscaling_target.backend.scalable_dimension
  policy_type        = "TargetTrackingScaling"
  target_tracking_scaling_policy_configuration {
    target_value = 60
    predefined_metric_specification { predefined_metric_type = "ECSServiceAverageCPUUtilization" }
    scale_in_cooldown  = 300
    scale_out_cooldown = 60
  }
}

# Weekly forecast job: runs the same image as a one-off task with a different command.
resource "aws_iam_role" "events" {
  name = "${local.name}-events"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "events.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy" "events_run_task" {
  role = aws_iam_role.events.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["ecs:RunTask"], Resource = [aws_ecs_task_definition.backend.arn_without_revision, "${aws_ecs_task_definition.backend.arn_without_revision}:*"] },
      { Effect = "Allow", Action = ["iam:PassRole"], Resource = [aws_iam_role.task_execution.arn, aws_iam_role.task.arn] }
    ]
  })
}

resource "aws_cloudwatch_event_rule" "weekly_forecast" {
  name                = "${local.name}-weekly-forecast"
  schedule_expression = var.forecast_schedule
}

resource "aws_cloudwatch_event_target" "weekly_forecast" {
  rule     = aws_cloudwatch_event_rule.weekly_forecast.name
  arn      = aws_ecs_cluster.main.arn
  role_arn = aws_iam_role.events.arn
  ecs_target {
    task_definition_arn = aws_ecs_task_definition.backend.arn
    launch_type         = "FARGATE"
    task_count          = 1
    network_configuration {
      subnets          = aws_subnet.app[*].id
      security_groups  = [aws_security_group.app.id]
      assign_public_ip = false
    }
  }
  input = jsonencode({ containerOverrides = [{ name = "backend", command = ["python", "-m", "scripts.run_forecast"] }] })
}
