-- 09: The schema for dbt snapshots (SCD Type 2 history). Safe to re-run.
-- Separate from MARTS because a snapshot can't be rebuilt from RAW: RAW.SHOP keeps only the
-- latest version of each row, so dropping this schema loses history for good.
-- Docs: https://docs.getdbt.com/docs/build/snapshots

USE ROLE SYSADMIN;

CREATE SCHEMA IF NOT EXISTS ANALYTICS.SNAPSHOTS
COMMENT = 'dbt snapshots: history that cannot be rebuilt. Do not drop';

USE ROLE SECURITYADMIN;

-- TRANSFORMER owns it, like the other ANALYTICS schemas, so dbt can create and merge the tables.
GRANT OWNERSHIP ON SCHEMA ANALYTICS.SNAPSHOTS TO ROLE TRANSFORMER COPY CURRENT GRANTS;

-- Should show TRANSFORMER as the owner.
SHOW SCHEMAS LIKE 'SNAPSHOTS' IN DATABASE ANALYTICS;
