# ECS Service Auto Scaling (Application Auto Scaling): min 1, max 3 tasks. Added at the owner's request.
# It changes the service's desired count; ECS then starts/stops tasks to match. This is separate from ECS
# replacing a crashed task, which happens at any desired count.
#
# Cost note: every extra task bills Fargate vCPU + memory AND one more public IPv4 address while it runs.
resource "aws_appautoscaling_target" "ecs" {
  service_namespace  = "ecs"
  scalable_dimension = "ecs:service:DesiredCount"
  resource_id        = "service/${aws_ecs_cluster.main.name}/${aws_ecs_service.api.name}"
  min_capacity       = var.min_tasks
  max_capacity       = var.max_tasks
}

# Target tracking on average CPU: the app is CPU-bound (one uvicorn worker, see LOAD_TEST_REPORT.md), so CPU is
# the signal that saturates first. Scale out fast (1 min), scale in slowly (5 min) to avoid flapping.
resource "aws_appautoscaling_policy" "cpu" {
  name               = "${var.project}-cpu-target"
  policy_type        = "TargetTrackingScaling"
  service_namespace  = aws_appautoscaling_target.ecs.service_namespace
  scalable_dimension = aws_appautoscaling_target.ecs.scalable_dimension
  resource_id        = aws_appautoscaling_target.ecs.resource_id

  target_tracking_scaling_policy_configuration {
    target_value       = var.cpu_target_percent
    scale_out_cooldown = 60
    scale_in_cooldown  = 300

    predefined_metric_specification {
      predefined_metric_type = "ECSServiceAverageCPUUtilization"
    }
  }
}
