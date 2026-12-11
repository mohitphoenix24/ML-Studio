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

variable "vpc_cidr" {
  type    = string
  default = "10.0.0.0/16"
}

variable "container_port" {
  description = "Port uvicorn listens on inside the container (matches the Dockerfile)."
  type        = number
  default     = 8000
}

variable "health_check_path" {
  description = "Existing FastAPI health route (backend/app/api/routes.py)."
  type        = string
  default     = "/api/health"
}

# --- Task size. Fargate only allows fixed CPU/memory pairs (0.5 vCPU = 512 CPU units supports 1-4 GB). ---
# The app uses ~220 MB RAM and is CPU-bound (~20 predictions/s per 0.25 vCPU in LOAD_TEST_REPORT.md).
variable "task_cpu" {
  description = "Fargate CPU units (256 = 0.25 vCPU, 512 = 0.5 vCPU, 1024 = 1 vCPU)."
  type        = number
  default     = 512
}

variable "task_memory" {
  description = "Fargate memory in MiB."
  type        = number
  default     = 1024
}

variable "image_tag" {
  description = "ECR image tag for the FIRST deployment. Later deployments are done by scripts/deploy.sh, which registers new task definition revisions; Terraform ignores those on the service."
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

variable "min_tasks" {
  description = "Autoscaling minimum (always at least this many tasks)."
  type        = number
  default     = 1
}

variable "max_tasks" {
  description = "Autoscaling maximum. Hard ceiling on Fargate cost."
  type        = number
  default     = 3
}

variable "cpu_target_percent" {
  description = "Scale out when average task CPU stays above this."
  type        = number
  default     = 60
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
