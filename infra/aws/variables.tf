# Values go in terraform.tfvars (gitignored). See terraform.tfvars.example.

variable "aws_region" {
  description = "AWS region of the bucket. Same region as Snowflake, so loads have no transfer cost."
  type        = string
  default     = "us-east-2"
}

variable "bucket_name" {
  description = "Name of the raw-zone bucket. Must be globally unique."
  type        = string
}

variable "snowflake_iam_user_arn" {
  description = "STORAGE_AWS_IAM_USER_ARN from DESCRIBE INTEGRATION S3_RAW_INT."
  type        = string

  validation {
    condition     = can(regex("^arn:aws:iam::[0-9]{12}:user/", var.snowflake_iam_user_arn))
    error_message = "Expected an IAM user ARN such as arn:aws:iam::123456789012:user/abc."
  }
}

variable "snowflake_external_id" {
  description = "STORAGE_AWS_EXTERNAL_ID from DESCRIBE INTEGRATION S3_RAW_INT."
  type        = string

  validation {
    condition     = length(var.snowflake_external_id) > 0
    error_message = "The external ID must not be empty: it is what stops other Snowflake customers from using this role."
  }
}
