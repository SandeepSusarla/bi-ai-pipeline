# The role Snowflake assumes to read the raw zone. Two separate questions:
#   trust policy      = WHO may use the role
#   permission policy = WHAT the role may do

# WHO: only our Snowflake account's IAM user, and only with our external ID.
data "aws_iam_policy_document" "snowflake_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "AWS"
      identifiers = [var.snowflake_iam_user_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "sts:ExternalId"
      values   = [var.snowflake_external_id]
    }
  }
}

# The role name must match STORAGE_AWS_ROLE_ARN in infra/snowflake/05_storage_integration.sql.
resource "aws_iam_role" "snowflake_s3_read" {
  name               = "bi-pipeline-snowflake-s3-read"
  description        = "Assumed by Snowflake to read the raw zone"
  assume_role_policy = data.aws_iam_policy_document.snowflake_trust.json
}

# WHAT: read-only, and only under raw/.
data "aws_iam_policy_document" "read_raw" {
  statement {
    sid       = "ReadRawFiles"
    actions   = ["s3:GetObject", "s3:GetObjectVersion"]
    resources = ["${aws_s3_bucket.raw.arn}/raw/*"]
  }

  statement {
    sid       = "ListRawPrefix"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.raw.arn]

    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["raw/*"]
    }
  }

  # Separate statement: this request has no prefix, so the condition above would deny it.
  statement {
    sid       = "GetBucketRegion"
    actions   = ["s3:GetBucketLocation"]
    resources = [aws_s3_bucket.raw.arn]
  }
}

resource "aws_iam_role_policy" "read_raw" {
  name   = "read-raw-zone"
  role   = aws_iam_role.snowflake_s3_read.id
  policy = data.aws_iam_policy_document.read_raw.json
}
