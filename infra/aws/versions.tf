# Which Terraform and provider versions this configuration works with.
# The exact provider version is pinned in .terraform.lock.hcl (committed, like uv.lock).
terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

# Credentials come from the AWS CLI's default profile; none are written here.
provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      project    = "bi-ai-pipeline"
      managed_by = "terraform"
    }
  }
}
