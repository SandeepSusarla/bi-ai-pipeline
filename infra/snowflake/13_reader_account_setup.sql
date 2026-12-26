-- 13: Set up the CONSUMER account. Run it THERE, not in our account: sign in at the URL that
-- SHOW MANAGED ACCOUNTS printed in script 12, with the admin name and password chosen there.
-- Replace <PROVIDER_LOCATOR> in Snowsight only.
-- Docs: https://docs.snowflake.com/en/user-guide/data-sharing-reader-config

USE ROLE ACCOUNTADMIN;

-- Queries here run on OUR credits, and our account's resource monitor does not cover them.
-- So the limit comes first, then the warehouse.
CREATE RESOURCE MONITOR IF NOT EXISTS READER_MONTHLY_LIMIT WITH
CREDIT_QUOTA = 2
FREQUENCY = MONTHLY
START_TIMESTAMP = IMMEDIATELY
TRIGGERS
ON 50 PERCENT DO NOTIFY
ON 90 PERCENT DO SUSPEND
ON 100 PERCENT DO SUSPEND_IMMEDIATE;

-- Covers every warehouse of this account, also ones the partner might create later. So READER_WH
-- must not name the monitor again: one monitor is set on the account or on warehouses, not both.
ALTER ACCOUNT SET RESOURCE_MONITOR = READER_MONTHLY_LIMIT;

-- Name the type: without it, our account created an ADAPTIVE warehouse, which has no fixed size.
-- Docs: https://docs.snowflake.com/en/user-guide/warehouses-adaptive
CREATE WAREHOUSE IF NOT EXISTS READER_WH
WAREHOUSE_TYPE = 'STANDARD'
WAREHOUSE_SIZE = 'XSMALL'
AUTO_SUSPEND = 60
AUTO_RESUME = TRUE
INITIALLY_SUSPENDED = TRUE
COMMENT = 'Paid by the data provider';

-- The share shows up as a read-only database. SYSADMIN reads it, so no role has to be created.
CREATE DATABASE IF NOT EXISTS PARTNER_DATA FROM SHARE <PROVIDER_LOCATOR>.PARTNER_DELIVERY_SHARE; -- noqa: PRS
GRANT IMPORTED PRIVILEGES ON DATABASE PARTNER_DATA TO ROLE SYSADMIN;
GRANT USAGE ON WAREHOUSE READER_WH TO ROLE SYSADMIN;

USE ROLE SYSADMIN;
USE WAREHOUSE READER_WH;

SELECT
    CUSTOMER_STATE,
    COUNT(*) AS N,
    COUNT(DELIVERY_KEY) AS VISIBLE_KEYS,
    MAX(DATA_AS_OF) AS DATA_AS_OF
FROM PARTNER_DATA.PARTNER.FCT_PARTNER_DELIVERIES
GROUP BY CUSTOMER_STATE; -- MG, RJ and SP only, VISIBLE_KEYS equal to N

SELECT *
FROM PARTNER_DATA.PARTNER.FCT_PARTNER_DELIVERY_MONTHLY
ORDER BY PURCHASE_MONTH DESC, ORDER_COUNT DESC
LIMIT 20;

-- SYSADMIN would see no monitors.
USE ROLE ACCOUNTADMIN;
SHOW RESOURCE MONITORS; -- quota 2, level ACCOUNT
SHOW WAREHOUSES; -- READER_WH: STANDARD, X-Small, auto_suspend 60. Drop any other warehouse you don't need
