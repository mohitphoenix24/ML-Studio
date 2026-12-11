resource "aws_cloudwatch_log_group" "api" {
  name              = "/ecs/${var.project}"
  retention_in_days = var.log_retention_days # bounded retention so logs don't accumulate (and bill) forever
}
