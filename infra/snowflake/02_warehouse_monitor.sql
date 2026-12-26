-- 02: The one warehouse, and the monthly spending limit. Safe to re-run.
-- Docs: https://docs.snowflake.com/en/user-guide/resource-monitors

USE ROLE SYSADMIN;

-- XSMALL = 1 credit per running hour, billed per second with a 60 s minimum per start.
-- Name the type: without it, our account created an ADAPTIVE warehouse, which has no fixed size.
-- Docs: https://docs.snowflake.com/en/user-guide/warehouses-adaptive
CREATE WAREHOUSE IF NOT EXISTS TRANSFORM_WH
WAREHOUSE_TYPE = 'STANDARD'
WAREHOUSE_SIZE = 'XSMALL'
AUTO_SUSPEND = 60
AUTO_RESUME = TRUE
INITIALLY_SUSPENDED = TRUE
COMMENT = 'Only warehouse of the BI AI pipeline';

GRANT USAGE ON WAREHOUSE TRANSFORM_WH TO ROLE LOADER;
GRANT USAGE ON WAREHOUSE TRANSFORM_WH TO ROLE TRANSFORMER;
GRANT USAGE ON WAREHOUSE TRANSFORM_WH TO ROLE REPORTER;
GRANT USAGE ON WAREHOUSE TRANSFORM_WH TO ROLE PARTNER_READER;

-- Only ACCOUNTADMIN can create a resource monitor. SUSPEND lets running queries finish,
-- and monitors cover warehouses only, not serverless features such as Snowpipe.
USE ROLE ACCOUNTADMIN;

CREATE RESOURCE MONITOR IF NOT EXISTS ACCOUNT_MONTHLY_LIMIT WITH
CREDIT_QUOTA = 30
FREQUENCY = MONTHLY
START_TIMESTAMP = IMMEDIATELY
TRIGGERS
ON 50 PERCENT DO NOTIFY
ON 90 PERCENT DO SUSPEND;

-- An account has one account-level monitor; this replaces any monitor set there before.
ALTER ACCOUNT SET RESOURCE_MONITOR = ACCOUNT_MONTHLY_LIMIT;
