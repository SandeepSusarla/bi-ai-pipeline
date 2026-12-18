output "bucket_name" {
  description = "Set this as S3_RAW_BUCKET in .env."
  value       = aws_s3_bucket.raw.bucket
}

output "snowflake_role_arn" {
  description = "Must equal STORAGE_AWS_ROLE_ARN of the integration S3_RAW_INT."
  value       = aws_iam_role.snowflake_s3_read.arn
}
