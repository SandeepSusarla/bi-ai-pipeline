-- 10: Who may see which partner rows: entitlements table, row access policy, masking policy.
-- Run in Snowsight BEFORE the first dbt build of the partner models: dbt attaches both policies
-- when it creates the views, so they must exist. Safe to re-run.
-- Docs: https://docs.snowflake.com/en/user-guide/security-row-intro
--       https://docs.snowflake.com/en/user-guide/security-column-intro

USE ROLE SYSADMIN;
USE WAREHOUSE TRANSFORM_WH;

-- Not in SHARE.PARTNER: PARTNER_READER can read every table there, and this one names all partners.
CREATE SCHEMA IF NOT EXISTS SHARE.GOVERNANCE
COMMENT = 'Entitlements and policies of the partner product. Never shared';

-- One row per reader and state. '*' means every state.
CREATE TABLE IF NOT EXISTS SHARE.GOVERNANCE.PARTNER_ENTITLEMENTS (
    PARTNER_NAME VARCHAR NOT NULL,
    CONSUMER_ACCOUNT VARCHAR NOT NULL, -- account locator, as CURRENT_ACCOUNT() returns it
    READER_ROLE VARCHAR, -- a role in OUR account. NULL for a real consumer account
    CUSTOMER_STATE VARCHAR NOT NULL,
    CAN_SEE_DELIVERY_KEY BOOLEAN NOT NULL,
    GRANTED_AT TIMESTAMP_LTZ NOT NULL DEFAULT CURRENT_TIMESTAMP()
);

-- Both policies match on CURRENT_ACCOUNT(). In a consumer account CURRENT_ROLE() is always NULL,
-- so a consumer can't gain access by creating a role called TRANSFORMER.
-- A policy runs with its owner's rights, so readers need no access to the entitlements table.
CREATE ROW ACCESS POLICY IF NOT EXISTS SHARE.GOVERNANCE.PARTNER_STATE_POLICY
AS(ROW_STATE VARCHAR) RETURNS BOOLEAN ->
EXISTS (
    SELECT 1
    FROM SHARE.GOVERNANCE.PARTNER_ENTITLEMENTS AS E
    WHERE
        E.CONSUMER_ACCOUNT = CURRENT_ACCOUNT()
        AND (E.READER_ROLE IS NULL OR E.READER_ROLE = CURRENT_ROLE())
        AND E.CUSTOMER_STATE = ROW_STATE -- noqa: RF03
)
OR EXISTS (
    SELECT 1
    FROM SHARE.GOVERNANCE.PARTNER_ENTITLEMENTS AS E
    WHERE
        E.CONSUMER_ACCOUNT = CURRENT_ACCOUNT()
        AND (E.READER_ROLE IS NULL OR E.READER_ROLE = CURRENT_ROLE())
        AND E.CUSTOMER_STATE = '*'
);

-- The key is shown if ANY of the reader's rows allows it; otherwise it is NULL.
CREATE MASKING POLICY IF NOT EXISTS SHARE.GOVERNANCE.DELIVERY_KEY_MASK
AS(VAL VARCHAR) RETURNS VARCHAR ->
CASE
    WHEN EXISTS (
        SELECT 1
        FROM SHARE.GOVERNANCE.PARTNER_ENTITLEMENTS AS E
        WHERE
            E.CONSUMER_ACCOUNT = CURRENT_ACCOUNT()
            AND (E.READER_ROLE IS NULL OR E.READER_ROLE = CURRENT_ROLE())
            AND E.CAN_SEE_DELIVERY_KEY
    ) THEN VAL
END;

-- TRANSFORMER may attach the policies to its views, but not change them or the entitlements.
GRANT USAGE ON SCHEMA SHARE.GOVERNANCE TO ROLE TRANSFORMER;
GRANT APPLY ON ROW ACCESS POLICY SHARE.GOVERNANCE.PARTNER_STATE_POLICY TO ROLE TRANSFORMER;
GRANT APPLY ON MASKING POLICY SHARE.GOVERNANCE.DELIVERY_KEY_MASK TO ROLE TRANSFORMER;

-- Readers inside our own account:
--   TRANSFORMER    sees everything, or the dbt tests would pass by checking zero rows;
--   PARTNER_READER sees two states and no key: the test reader of script 11.
MERGE INTO SHARE.GOVERNANCE.PARTNER_ENTITLEMENTS AS T
USING (
    SELECT
        COLUMN1 AS PARTNER_NAME,
        COLUMN2 AS READER_ROLE,
        COLUMN3 AS CUSTOMER_STATE,
        COLUMN4 AS CAN_SEE_DELIVERY_KEY,
        CURRENT_ACCOUNT() AS CONSUMER_ACCOUNT
    FROM VALUES
        ('internal: dbt tests', 'TRANSFORMER', '*', TRUE),
        ('internal: access tests', 'PARTNER_READER', 'SP', FALSE),
        ('internal: access tests', 'PARTNER_READER', 'RJ', FALSE)
) AS S
    ON
        T.CONSUMER_ACCOUNT = S.CONSUMER_ACCOUNT
        AND T.READER_ROLE = S.READER_ROLE
        AND T.CUSTOMER_STATE = S.CUSTOMER_STATE
WHEN NOT MATCHED THEN
    INSERT (PARTNER_NAME, CONSUMER_ACCOUNT, READER_ROLE, CUSTOMER_STATE, CAN_SEE_DELIVERY_KEY)
    VALUES (S.PARTNER_NAME, S.CONSUMER_ACCOUNT, S.READER_ROLE, S.CUSTOMER_STATE, S.CAN_SEE_DELIVERY_KEY);

-- Should show 3 rows, all with your own account locator.
SELECT * FROM SHARE.GOVERNANCE.PARTNER_ENTITLEMENTS; -- noqa: AM04
