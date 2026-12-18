-- 04: PIPELINE_SVC, the user that scripts, dbt and Airflow sign in with. Safe to re-run.
-- TYPE = SERVICE means no password and no interactive login: key pair only.
-- Docs: https://docs.snowflake.com/en/user-guide/key-pair-auth
--
-- Replace <PASTE_PUBLIC_KEY> in Snowsight only, never in this file. Paste the PUBLIC key
-- as one line, without the BEGIN/END lines.

USE ROLE USERADMIN;

CREATE USER IF NOT EXISTS PIPELINE_SVC
    TYPE = SERVICE
    DEFAULT_ROLE = LOADER
    DEFAULT_WAREHOUSE = TRANSFORM_WH
    -- () = only the role in use counts, so LOADER sessions don't also get TRANSFORMER's rights.
    DEFAULT_SECONDARY_ROLES = ()
    COMMENT = 'Service user of the BI AI pipeline';

-- Separate from CREATE, so re-running the script with a new key rotates it.
ALTER USER PIPELINE_SVC SET RSA_PUBLIC_KEY = '<PASTE_PUBLIC_KEY>';

USE ROLE SECURITYADMIN;

GRANT ROLE LOADER TO USER PIPELINE_SVC;
GRANT ROLE TRANSFORMER TO USER PIPELINE_SVC;

-- RSA_PUBLIC_KEY_FP should show a fingerprint (SHA256:...).
DESCRIBE USER PIPELINE_SVC;
