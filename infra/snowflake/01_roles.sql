-- 01: Account roles, one per job. Safe to re-run.
-- Run in Snowsight as a user who can use USERADMIN and SECURITYADMIN.
-- Docs: https://docs.snowflake.com/en/user-guide/security-access-control-overview

USE ROLE USERADMIN;

CREATE ROLE IF NOT EXISTS LOADER
COMMENT = 'Writes RAW: COPY INTO and dlt';
CREATE ROLE IF NOT EXISTS TRANSFORMER
COMMENT = 'Reads RAW, builds ANALYTICS and SHARE with dbt';
CREATE ROLE IF NOT EXISTS REPORTER
COMMENT = 'Reads ANALYTICS.MARTS: Power BI and the Ask-Data app';
CREATE ROLE IF NOT EXISTS PARTNER_READER
COMMENT = 'Reads only the de-identified partner product in SHARE';

-- Every custom role rolls up to SYSADMIN, so an admin can always manage what it owns.
USE ROLE SECURITYADMIN;

GRANT ROLE LOADER TO ROLE SYSADMIN;
GRANT ROLE TRANSFORMER TO ROLE SYSADMIN;
GRANT ROLE REPORTER TO ROLE SYSADMIN;
GRANT ROLE PARTNER_READER TO ROLE SYSADMIN;
