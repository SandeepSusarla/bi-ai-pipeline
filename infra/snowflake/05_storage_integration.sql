-- 05: Storage integration: how Snowflake signs in to AWS without a stored key.
-- Docs: https://docs.snowflake.com/en/user-guide/data-load-s3-config-storage-integration
--
-- Replace <AWS_ACCOUNT_ID> (12 digits) and <BUCKET> in Snowsight only.
-- The IAM role doesn't exist yet. That's fine: Snowflake only checks it on first use.
--
-- Never change this to CREATE OR REPLACE: that generates a new external ID, and the IAM
-- role would stop trusting Snowflake until Terraform is applied again.

USE ROLE ACCOUNTADMIN;

CREATE STORAGE INTEGRATION IF NOT EXISTS S3_RAW_INT
TYPE = EXTERNAL_STAGE
STORAGE_PROVIDER = 'S3'
ENABLED = TRUE
STORAGE_AWS_ROLE_ARN = 'arn:aws:iam::<AWS_ACCOUNT_ID>:role/bi-pipeline-snowflake-s3-read'
STORAGE_ALLOWED_LOCATIONS = ('s3://<BUCKET>/raw/');

GRANT USAGE ON INTEGRATION S3_RAW_INT TO ROLE LOADER;

-- Copy STORAGE_AWS_IAM_USER_ARN and STORAGE_AWS_EXTERNAL_ID into
-- infra/aws/terraform.tfvars.
DESCRIBE INTEGRATION S3_RAW_INT;
