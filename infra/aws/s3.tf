# The raw zone. Files live under raw/, which is just a key prefix: S3 has no real folders.
resource "aws_s3_bucket" "raw" {
  bucket = var.bucket_name
}

# Block every way of making the bucket or an object public.
resource "aws_s3_bucket_public_access_block" "raw" {
  bucket = aws_s3_bucket.raw.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Overwriting or deleting a file keeps the old version, so a bad upload can be undone.
resource "aws_s3_bucket_versioning" "raw" {
  bucket = aws_s3_bucket.raw.id

  versioning_configuration {
    status = "Enabled"
  }
}

# Clean up what nobody needs. Current files are never expired.
resource "aws_s3_bucket_lifecycle_configuration" "raw" {
  bucket = aws_s3_bucket.raw.id

  # Versioning must be on before a rule about old versions makes sense.
  depends_on = [aws_s3_bucket_versioning.raw]

  rule {
    id     = "clean-up-raw"
    status = "Enabled"

    filter {
      prefix = "raw/"
    }

    noncurrent_version_expiration {
      noncurrent_days = 30
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}
