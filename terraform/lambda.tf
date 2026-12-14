# The API as an AWS Lambda container image behind a Function URL.
#
#   browser -> Netlify (/api/* proxy) -> Lambda Function URL (HTTPS, permanent) -> Lambda Web Adapter -> FastAPI
#
# Lambda is billed per request and per millisecond of run time, so an idle API costs ~nothing. There is no VPC, load
# balancer, NAT or task IP to manage; the Function URL never changes. Scaling is automatic (one execution environment
# per concurrent request). The first request after a quiet period pays a "cold start" while the models load.

data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

# Execution role: lets Lambda write logs, nothing else (the app calls no AWS APIs).
resource "aws_iam_role" "lambda" {
  name               = "${var.project}-lambda"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

resource "aws_iam_role_policy_attachment" "lambda_logs" {
  role       = aws_iam_role.lambda.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_lambda_function" "api" {
  function_name = var.project
  role          = aws_iam_role.lambda.arn
  package_type  = "Image"
  image_uri     = "${aws_ecr_repository.api.repository_url}:${var.image_tag}"
  architectures = ["x86_64"]        # scripts/deploy.sh builds --platform linux/amd64
  memory_size   = var.lambda_memory # CPU scales with memory (1769 MB = 1 vCPU)
  timeout       = var.lambda_timeout

  # null = no cap. A cap protects the bill (and the account's shared concurrency pool) from a flood of requests.
  reserved_concurrent_executions = var.reserved_concurrency

  environment {
    variables = {
      # Only variable the app needs; names come from backend/app/core/config.py (prefix XGB_).
      XGB_CORS_ORIGINS = jsonencode(var.cors_origins)
    }
  }

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.lambda.name
  }

  # scripts/deploy.sh pushes new images with `aws lambda update-function-code`; don't let Terraform roll them back.
  lifecycle {
    ignore_changes = [image_uri]
  }

  depends_on = [aws_iam_role_policy_attachment.lambda_logs]
}

# Public HTTPS endpoint, no AWS auth (the app is a public demo API, same exposure as the old load balancer).
# Buffered mode: normal request/response, which is what FastAPI + JSON need.
resource "aws_lambda_function_url" "api" {
  function_name      = aws_lambda_function.api.function_name
  authorization_type = "NONE"
  invoke_mode        = "BUFFERED"
}

# A public Function URL needs BOTH permissions (AWS requires the second one for URLs created from late 2025).
resource "aws_lambda_permission" "url_public" {
  statement_id           = "FunctionURLAllowPublicAccess"
  action                 = "lambda:InvokeFunctionUrl"
  function_name          = aws_lambda_function.api.function_name
  principal              = "*"
  function_url_auth_type = "NONE"
}

resource "aws_lambda_permission" "invoke_via_url" {
  statement_id             = "FunctionURLInvokeAllowPublicAccess"
  action                   = "lambda:InvokeFunction"
  function_name            = aws_lambda_function.api.function_name
  principal                = "*"
  invoked_via_function_url = true
}
