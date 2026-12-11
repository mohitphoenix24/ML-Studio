resource "aws_ecs_cluster" "main" {
  name = "${var.project}-cluster"
  # Container Insights is left off: it adds CloudWatch charges.
}

resource "aws_ecs_task_definition" "api" {
  family                   = var.project
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.task_cpu
  memory                   = var.task_memory
  execution_role_arn       = aws_iam_role.task_execution.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64" # scripts/deploy.sh builds --platform linux/amd64
  }

  container_definitions = jsonencode([{
    name      = "api"
    image     = "${aws_ecr_repository.api.repository_url}:${var.image_tag}"
    essential = true

    portMappings = [{ containerPort = var.container_port, protocol = "tcp" }]

    # Only variable the app needs; names come from backend/app/core/config.py (prefix XGB_).
    environment = [
      { name = "XGB_CORS_ORIGINS", value = jsonencode(var.cors_origins) },
    ]

    # Same probe as the Dockerfile HEALTHCHECK; startPeriod covers process start + model loading.
    healthCheck = {
      command     = ["CMD-SHELL", "curl -fsS http://127.0.0.1:${var.container_port}${var.health_check_path} || exit 1"]
      interval    = 30
      timeout     = 5
      retries     = 3
      startPeriod = 60
    }

    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.api.name
        "awslogs-region"        = var.aws_region
        "awslogs-stream-prefix" = "api"
      }
    }
  }])
}

resource "aws_ecs_service" "api" {
  name            = "${var.project}-service"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.api.arn
  launch_type     = "FARGATE"

  # Starting count. autoscaling.tf (Application Auto Scaling, 1-3 tasks) then moves it so Terraform must
  # not reset it (see ignore_changes below). If a task dies ECS starts a replacement to get back to the
  # current desired count - that is self-healing, not scaling.
  desired_count = 1

  # Stop-before-start deployments: old tasks are stopped before new ones start (never more than desired, so
  # no extra cost), at the price of ~1-2 minutes of downtime per deploy. NOT zero-downtime. Note: if the
  # service has scaled out, a deploy stops ALL tasks at once.
  deployment_minimum_healthy_percent = 0
  deployment_maximum_percent         = 100

  # If a new task keeps failing to become healthy, stop retrying and go back to the previous revision.
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  # Ignore ELB/container health for this long after start so slow model loading isn't mistaken for failure.
  health_check_grace_period_seconds = 90
  wait_for_steady_state             = true

  network_configuration {
    subnets          = aws_subnet.public[*].id
    security_groups  = [aws_security_group.ecs.id]
    assign_public_ip = true # needed to reach ECR/CloudWatch without a NAT Gateway; SG blocks all but the ALB
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.api.arn
    container_name   = "api"
    container_port   = var.container_port
  }

  depends_on = [aws_lb_listener.http]

  # scripts/deploy.sh registers new task definition revisions, and autoscaling owns desired_count;
  # don't let Terraform roll either back.
  lifecycle {
    ignore_changes = [task_definition, desired_count]
  }
}
