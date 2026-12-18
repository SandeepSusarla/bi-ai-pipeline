-- 06: CSV file format and the external stage on the S3 raw zone. Safe to re-run.
-- Run after `terraform apply`. Replace <BUCKET> in Snowsight only.
-- Docs: https://docs.snowflake.com/en/sql-reference/sql/create-file-format

USE ROLE LOADER;
USE WAREHOUSE TRANSFORM_WH;

CREATE FILE FORMAT IF NOT EXISTS RAW.OLIST_FILES.CSV_WITH_HEADER
    TYPE = CSV
    -- Read column names from the first line, so COPY can match columns by name.
    PARSE_HEADER = TRUE
    -- Review comments contain commas and line breaks inside quotes.
    FIELD_OPTIONALLY_ENCLOSED_BY = '"'
    -- The default is backslash, which would alter the few comments that contain one.
    ESCAPE_UNENCLOSED_FIELD = NONE
    NULL_IF = ('')
    -- Required because COPY adds metadata columns that are not in the file. Rows of uneven
    -- length within one file are still an error, whatever this is set to.
    ERROR_ON_COLUMN_COUNT_MISMATCH = FALSE
    COMMENT = 'Comma-separated, quoted, header row, UTF-8';

CREATE STAGE IF NOT EXISTS RAW.OLIST_FILES.S3_RAW_STAGE
    URL = 's3://<BUCKET>/raw/olist/'
    STORAGE_INTEGRATION = S3_RAW_INT
    FILE_FORMAT = RAW.OLIST_FILES.CSV_WITH_HEADER
    COMMENT = 'Olist files in the S3 raw zone';

-- Proves the trust works: an empty list is fine before the first upload, an
-- "Error assuming AWS_ROLE" is not.
LIST @RAW.OLIST_FILES.S3_RAW_STAGE;
