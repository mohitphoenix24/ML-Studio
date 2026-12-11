terraform {
  required_version = ">= 1.5"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.60, < 7.0"
    }
  }

  # State is LOCAL (terraform.tfstate in this folder, git-ignored). That is fine for a one-person demo, but
  # for real use move it to an S3 bucket (versioning + encryption + `use_lockfile = true` for state locking)
  # so a lost laptop or two concurrent applies can't corrupt or lose your record of what exists.
}

provider "aws" {
  region = var.aws_region

  # Credentials come from the environment / ~/.aws (never hard-coded here).
  default_tags {
    tags = {
      Project   = var.project
      ManagedBy = "terraform"
    }
  }
}
