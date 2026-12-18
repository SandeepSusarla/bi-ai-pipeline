# 0003: Files reach RAW through S3, a storage integration and an audited COPY INTO

- **Status:** accepted
- **Date:** 2026-12-18

## Context
The Olist files (products, sellers, geolocation, category translation, reviews) sit on a laptop.
Snowflake needs them without a stored AWS key, reruns must not duplicate data, and a bad file
must be visible. The account also needs roles and a spending limit before anything runs in it.

## Decision
- **One role per job.** LOADER owns the RAW schemas, TRANSFORMER reads RAW and owns ANALYTICS and
  SHARE, REPORTER reads only MARTS, PARTNER_READER reads only SHARE.PARTNER. `PIPELINE_SVC` is a
  `TYPE = SERVICE` user (key pair only) with no default secondary roles, so a LOADER session
  does not also carry TRANSFORMER's rights.
- **Storage integration instead of keys.** Snowflake assumes an IAM role that trusts only our
  Snowflake account's IAM user *and* our external ID, and can only read `raw/`.
- **Integration before IAM role.** The role's ARN is predictable, so creating the integration first
  gives the two identity values, and Terraform creates the role once with the right trust policy.
- **Terraform for AWS, SQL scripts for Snowflake.** The scripts are run by hand in Snowsight, so no
  admin credentials live on the laptop. Terraform state is local.
- **Text columns, matched by header name.** RAW keeps what arrived, plus `_SOURCE_FILE`,
  `_SOURCE_ROW` and `_LOADED_AT`. dbt casts the types.
- **`ON_ERROR = SKIP_FILE`.** A file loads completely or not at all. Good files still load, and the
  command exits non-zero.
- **COPY and its audit rows share one transaction,** so no file is loaded without an audit row.

## Alternatives considered
- **AWS access key in the stage:** a long-lived secret to store and rotate.
- **`ON_ERROR = CONTINUE`:** loads the good rows of a bad file, which leaves partial files to repair.
- **Snowpipe:** loads on arrival, but is serverless (outside the resource monitor) and
  unnecessary for one batch a day.
- **Truncate and reload:** simple, but loses history and reloads a million geolocation rows every time.
- **Terraform for Snowflake too:** needs an admin credential on the laptop.

## Consequences
- RAW is append-only. If a file's content changes, COPY loads the new version next to the old rows, so
  dbt must keep the latest load per key.
- COPY's load history lasts 64 days. Reloading older files needs care (see the runbook).
- `CREATE OR REPLACE` on the integration generates a new external ID and breaks the trust until
  `terraform.tfvars` is updated and applied.
- The resource monitor covers warehouses only and lets running queries finish, so it is a limit,
  not an exact cap.
