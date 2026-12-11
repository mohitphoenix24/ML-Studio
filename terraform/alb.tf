resource "aws_lb" "api" {
  name               = "${var.project}-alb"
  load_balancer_type = "application"
  internal           = false
  security_groups    = [aws_security_group.alb.id]
  subnets            = aws_subnet.public[*].id

  drop_invalid_header_fields = true
  idle_timeout               = 60
}

# target_type = "ip": Fargate tasks have their own network interface (awsvpc), so the ALB targets task IPs.
# ECS registers/deregisters them automatically as tasks start and stop.
resource "aws_lb_target_group" "api" {
  name                 = "${var.project}-tg"
  port                 = var.container_port
  protocol             = "HTTP"
  target_type          = "ip"
  vpc_id               = aws_vpc.main.id
  deregistration_delay = 30

  # Deliberately tolerant: the app runs one worker on a small CPU, and a busy-but-healthy task must not be
  # replaced because one probe was slow. Unhealthy after 5 misses x 30 s = ~150 s.
  health_check {
    path                = var.health_check_path
    protocol            = "HTTP"
    matcher             = "200"
    interval            = 30
    timeout             = 10
    healthy_threshold   = 2
    unhealthy_threshold = 5
  }
}

# No domain => no ACM certificate => no HTTPS listener. HTTP:80 forwards straight to the target group.
# Netlify terminates the browser's HTTPS and proxies /api/* to this listener.
resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.api.arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.api.arn
  }
}
