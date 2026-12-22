-- 12: The share, and the reader account that consumes it. Run only after every check in 11 passed.
-- Replace <PLACEHOLDERS> in Snowsight only, never in this file.
-- Docs: https://docs.snowflake.com/en/user-guide/data-sharing-multiple-db
--       https://docs.snowflake.com/en/user-guide/data-sharing-reader-create

USE ROLE ACCOUNTADMIN;
USE WAREHOUSE TRANSFORM_WH;

-- A. The share: a named list of grants. No data is copied. Safe to re-run.
CREATE SHARE IF NOT EXISTS PARTNER_DELIVERY_SHARE
COMMENT = 'De-identified delivery performance';

GRANT USAGE ON DATABASE SHARE TO SHARE PARTNER_DELIVERY_SHARE;
GRANT USAGE ON SCHEMA SHARE.PARTNER TO SHARE PARTNER_DELIVERY_SHARE;
-- The views read a table in ANALYTICS. REFERENCE_USAGE lets the share resolve it; it does not let
-- the consumer see or query ANALYTICS. It must come before the SELECT grants.
GRANT REFERENCE_USAGE ON DATABASE ANALYTICS TO SHARE PARTNER_DELIVERY_SHARE;
GRANT SELECT ON VIEW SHARE.PARTNER.FCT_PARTNER_DELIVERY_MONTHLY TO SHARE PARTNER_DELIVERY_SHARE;
GRANT SELECT ON VIEW SHARE.PARTNER.FCT_PARTNER_DELIVERIES TO SHARE PARTNER_DELIVERY_SHARE;

-- Exactly five grants: database, schema, reference usage and the two views.
SHOW GRANTS TO SHARE PARTNER_DELIVERY_SHARE;

-- B. The reader account. If this fails because sharing or reader accounts are not enabled, skip
-- to D (a second trial account). It costs nothing until a warehouse runs in it (script 13).
CREATE MANAGED ACCOUNT PARTNER_READER_ACCOUNT -- noqa: PRS
ADMIN_NAME = '<READER_ADMIN_NAME>', ADMIN_PASSWORD = '<READER_ADMIN_PASSWORD>', TYPE = READER;

-- Note the locator and the URL. The account can take a few minutes to be ready.
SHOW MANAGED ACCOUNTS;

-- C. Entitle the consumer first, then add it to the share. Until it has rows here it sees nothing.
INSERT INTO SHARE.GOVERNANCE.PARTNER_ENTITLEMENTS
(PARTNER_NAME, CONSUMER_ACCOUNT, READER_ROLE, CUSTOMER_STATE, CAN_SEE_DELIVERY_KEY)
VALUES
('logistics partner', '<CONSUMER_LOCATOR>', NULL, 'SP', TRUE),
('logistics partner', '<CONSUMER_LOCATOR>', NULL, 'RJ', TRUE),
('logistics partner', '<CONSUMER_LOCATOR>', NULL, 'MG', TRUE);

ALTER SHARE PARTNER_DELIVERY_SHARE ADD ACCOUNTS = <CONSUMER_LOCATOR>;

-- Our own locator: script 13 needs it.
SELECT CURRENT_ACCOUNT() AS PROVIDER_LOCATOR;

-- D. Only if B failed: a second trial (Enterprise, AWS, US East (Ohio)) as the consumer. There, run
--      SELECT CURRENT_ORGANIZATION_NAME(), CURRENT_ACCOUNT_NAME(), CURRENT_ACCOUNT();
--    Use its CURRENT_ACCOUNT() as <CONSUMER_LOCATOR> in the INSERT of C, and add it by its full name:
--      ALTER SHARE PARTNER_DELIVERY_SHARE ADD ACCOUNTS = <ORGANIZATION>.<ACCOUNT_NAME>;

-- To stop sharing with a consumer, at once:
--      ALTER SHARE PARTNER_DELIVERY_SHARE REMOVE ACCOUNTS = <CONSUMER_LOCATOR>;
-- To delete the reader account and everything in it:
--      DROP MANAGED ACCOUNT PARTNER_READER_ACCOUNT;
