-- 14: POWERBI_SVC, the user that Power BI signs in with. Safe to re-run.
-- Key pair only (TYPE = SERVICE has no password), and REPORTER only, so it can read ANALYTICS.MARTS
-- and nothing else. This script gives a new user the role; it does not change the role's grants.
-- Docs: https://docs.snowflake.com/en/user-guide/key-pair-auth
--
-- Replace <PASTE_PUBLIC_KEY> in Snowsight only, never in this file. Paste the PUBLIC key
-- as one line, without the BEGIN/END lines.

USE ROLE USERADMIN;

CREATE USER IF NOT EXISTS POWERBI_SVC
    TYPE = SERVICE
    DEFAULT_ROLE = REPORTER
    DEFAULT_WAREHOUSE = TRANSFORM_WH
    DEFAULT_SECONDARY_ROLES = ()
    COMMENT = 'Power BI: reads the marts as REPORTER';

-- Separate from CREATE, so re-running the script with a new key rotates it.
ALTER USER POWERBI_SVC SET RSA_PUBLIC_KEY = '<PASTE_PUBLIC_KEY>';

USE ROLE SECURITYADMIN;

GRANT ROLE REPORTER TO USER POWERBI_SVC;

-- Checks. Run them one at a time.
DESCRIBE USER POWERBI_SVC; -- RSA_PUBLIC_KEY_FP shows a fingerprint (SHA256:...)
SHOW GRANTS TO USER POWERBI_SVC; -- REPORTER only
SHOW GRANTS TO ROLE REPORTER; -- USAGE on TRANSFORM_WH, ANALYTICS and MARTS; SELECT on the marts

-- Can REPORTER see when the marts were built? The report shows this date. Must not be NULL.
USE ROLE REPORTER;
USE SECONDARY ROLES NONE;
USE WAREHOUSE TRANSFORM_WH;
SELECT MAX(LAST_ALTERED) AS MARTS_BUILT_AT
FROM ANALYTICS.INFORMATION_SCHEMA.TABLES
WHERE TABLE_SCHEMA = 'MARTS';
