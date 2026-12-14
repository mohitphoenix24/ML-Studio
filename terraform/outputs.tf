output "api_url" {
  description = "Permanent HTTPS address of the API (put this host in frontend/public/_redirects)."
  value       = trimsuffix(aws_lambda_function_url.api.function_url, "/")
}

output "ecr_repository_url" {
  value = aws_ecr_repository.api.repository_url
}

output "lambda_function" {
  value = aws_lambda_function.api.function_name
}

output "log_group" {
  value = aws_cloudwatch_log_group.lambda.name
}
