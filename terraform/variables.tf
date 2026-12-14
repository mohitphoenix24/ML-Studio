variable "aws_region" {
  description = "AWS region for everything."
  type        = string
  default     = "ap-south-1" # Mumbai
}

variable "project" {
  description = "Name prefix for all resources."
  type        = string
  default     = "xgb-api"
}

variable "image_tag" {
  description = "ECR image tag for the FIRST deployment. Later deployments are done by scripts/deploy.sh (aws lambda update-function-code); Terraform ignores image changes on the function."
  type        = string
}

variable "cors_origins" {
  description = "Allowed browser origins for FastAPI CORS (XGB_CORS_ORIGINS). Netlify proxies /api so the browser is same-origin and this is only a backstop; add your Netlify URL here."
  type        = list(string)
  default     = ["http://localhost:5173"]
}

variable "log_retention_days" {
  type    = number
  default = 14
}

variable "ecr_keep_images" {
  description = "How many recent images the ECR lifecycle policy keeps."
  type        = number
  default     = 5
}

variable "github_repo" {
  description = "GitHub repo (owner/name) whose main branch may deploy via OIDC."
  type        = string
  default     = "mohitphoenix24/ML-Studio"
}

variable "github_repo_subject" {
  description = "Repo as it appears in GitHub's OIDC token subject: owner@<owner-id>/repo@<repo-id> (seen in CloudTrail on a login attempt)."
  type        = string
  default     = "mohitphoenix24@242956059/ML-Studio@1492521884"
}

# The app uses ~220 MB RAM and is CPU-bound; Lambda CPU scales with memory (1769 MB = 1 full vCPU).
variable "lambda_memory" {
  description = "Lambda memory in MB (more memory = proportionally more CPU = faster predictions, higher cost per ms)."
  type        = number
  default     = 1024
}

variable "lambda_timeout" {
  description = "Seconds before Lambda aborts a request. Covers a cold start (models load) plus the prediction."
  type        = number
  default     = 30
}

variable "reserved_concurrency" {
  description = "Max simultaneous executions (cost / abuse cap). null = no cap. Setting it needs the account's Lambda concurrency quota to be >= 110."
  type        = number
  default     = null
}
