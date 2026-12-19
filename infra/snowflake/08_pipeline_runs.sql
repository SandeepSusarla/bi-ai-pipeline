-- 08: What the dlt loads need: a staging schema and the run log. Safe to re-run.
-- Docs: https://dlthub.com/docs/dlt-ecosystem/staging

USE ROLE SYSADMIN;

-- dlt writes each batch here, then merges it into RAW.SHOP or RAW.FX.
CREATE SCHEMA IF NOT EXISTS RAW.SHOP_STAGING COMMENT = 'Merge batches of the dlt loads. Not for reading';

USE ROLE SECURITYADMIN;

GRANT OWNERSHIP ON SCHEMA RAW.SHOP_STAGING TO ROLE LOADER COPY CURRENT GRANTS;

USE ROLE LOADER;

-- One row per dlt run, written by ingestion/run_log.py.
CREATE TABLE IF NOT EXISTS RAW.AUDIT.PIPELINE_RUNS (
    RUN_ID VARCHAR NOT NULL,
    PIPELINE_NAME VARCHAR NOT NULL, -- shop or fx
    STARTED_AT TIMESTAMP_LTZ NOT NULL,
    ENDED_AT TIMESTAMP_LTZ, -- NULL while running, or if the process was killed
    STATUS VARCHAR NOT NULL, -- RUNNING, SUCCEEDED or FAILED
    ROWS_PER_TABLE VARIANT, -- rows sent to the merge, e.g. {"orders": 250}
    ERROR_MESSAGE VARCHAR
);

-- Both should show LOADER as the owner.
SHOW SCHEMAS LIKE 'SHOP_STAGING' IN DATABASE RAW;
SHOW TABLES LIKE 'PIPELINE_RUNS' IN SCHEMA RAW.AUDIT;
