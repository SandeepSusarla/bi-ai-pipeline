-- 15: ASKDATA_SVC, the user of the Ask-the-data app, the daily digest and the MCP server. Safe to re-run.
-- Key pair only (TYPE = SERVICE has no password), and REPORTER only: it can read ANALYTICS.MARTS and
-- nothing else, whatever SQL an AI model writes. The guard in apps/ask_data/guard.py is a second lock.
-- Docs: https://docs.snowflake.com/en/user-guide/key-pair-auth
--
-- Replace <PASTE_PUBLIC_KEY> in Snowsight only, never in this file. Paste the PUBLIC key
-- as one line, without the BEGIN/END lines.

USE ROLE USERADMIN;

CREATE USER IF NOT EXISTS ASKDATA_SVC
    TYPE = SERVICE
    DEFAULT_ROLE = REPORTER
    DEFAULT_WAREHOUSE = TRANSFORM_WH
    DEFAULT_SECONDARY_ROLES = ()
    COMMENT = 'Ask-the-data app, daily digest and MCP server: read the marts as REPORTER';

-- Limits that hold even if the app forgets to set them: 30 s per query, 60 s waiting in the queue.
ALTER USER ASKDATA_SVC SET
STATEMENT_TIMEOUT_IN_SECONDS = 30
STATEMENT_QUEUED_TIMEOUT_IN_SECONDS = 60;

-- Separate from CREATE, so re-running the script with a new key rotates it.
ALTER USER ASKDATA_SVC SET RSA_PUBLIC_KEY = '<PASTE_PUBLIC_KEY>';

USE ROLE SECURITYADMIN;

GRANT ROLE REPORTER TO USER ASKDATA_SVC;

-- Checks. Run them one at a time.
DESCRIBE USER ASKDATA_SVC; -- RSA_PUBLIC_KEY_FP shows a fingerprint (SHA256:...)
SHOW GRANTS TO USER ASKDATA_SVC; -- REPORTER only
SHOW PARAMETERS LIKE 'STATEMENT%TIMEOUT%' IN USER ASKDATA_SVC; -- 30 and 60, level USER
