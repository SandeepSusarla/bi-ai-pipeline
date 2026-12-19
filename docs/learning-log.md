# Learning log

What I learned in each phase, in my own words, with links.

<!-- Copy this block per entry.
## YYYY-MM-DD: Phase N: <topic>
- **Concept:**
- **Compared to what I know:**
- **Gotcha:**
- **Docs:**
-->

## 2026-12-17: Phase 0: project scaffold

### uv
- **Concept:** One tool that installs Python, creates the virtualenv and resolves dependencies into `uv.lock`, so every machine and CI get identical package versions.
- **Compared to what I know:** like deploying a fixed, versioned Informatica repository export instead of "whatever is on the dev box".
- **Gotcha:** CI runs `uv sync --locked`, which fails if `pyproject.toml` changed without re-locking. Run `uv lock` and commit `uv.lock`.
- **Docs:** https://docs.astral.sh/uv/

### pre-commit
- **Concept:** Git hooks that run linters on staged files before a commit is created.
- **Compared to what I know:** like a code-review checklist enforced automatically before a PL/SQL package is promoted.
- **Docs:** https://pre-commit.com/

### gitleaks
- **Concept:** Scans staged changes for patterns that look like credentials (AWS keys, private keys, tokens) and blocks the commit.
- **Docs:** https://github.com/gitleaks/gitleaks

## 2026-12-17: Phase 1: sources

### Postgres COPY
- **Concept:** `COPY table FROM STDIN` streams rows into Postgres in one command, much faster than row-by-row INSERTs. psycopg exposes it as `cursor.copy()`.
- **Compared to what I know:** SQL*Loader direct path in Oracle, or `COPY INTO` in Snowflake.
- **Docs:** https://www.postgresql.org/docs/16/sql-copy.html · https://www.psycopg.org/psycopg3/docs/basic/copy.html

### INSERT ... ON CONFLICT (upsert)
- **Concept:** if the insert hits a primary-key conflict, either skip it (`DO NOTHING`) or update the existing row (`DO UPDATE SET col = EXCLUDED.col`). `EXCLUDED` is the row you tried to insert.
- **Compared to what I know:** a `MERGE ... WHEN MATCHED THEN UPDATE WHEN NOT MATCHED THEN INSERT` in Oracle or Snowflake, keyed on the PK.
- **Docs:** https://www.postgresql.org/docs/16/sql-insert.html#SQL-ON-CONFLICT

### Idempotent loads
- **Concept:** running the same load twice leaves the same end state. Here that comes from upserts, a `WHERE ... IS DISTINCT FROM` guard on updates and a random generator seeded with the date.
- **Compared to what I know:** an Informatica session that can be restarted after a failure without creating duplicates.
- **Gotcha:** `random.Random(seed)` gives the same picks only if the input list is in the same order, which is why the candidate query has an `ORDER BY`.

### Retries with exponential backoff
- **Concept:** on a temporary failure (timeout, 429, 5xx), wait 1 s, 2 s, 4 s, ... and try again. 4xx errors other than 429 are not retried, because they won't fix themselves. Always set a `timeout`: `requests` waits forever by default.
- **Docs:** https://requests.readthedocs.io/en/latest/user/advanced/#timeouts

### pytest fixtures and integration tests
- **Concept:** a fixture is setup code that a test asks for by name (e.g. `conn`). Our `conn` fixture creates a fresh `shop_test` schema and drops it afterwards. When Postgres is down, the test skips locally and fails in CI (`REQUIRE_POSTGRES=1`).
- **Docs:** https://docs.pytest.org/en/stable/how-to/fixtures.html

## 2026-12-18: Phase 2: Snowflake and AWS foundations

### Storage integration and AssumeRole
- **Concept:** Snowflake signs in to AWS by assuming an IAM role and gets temporary credentials. The trust policy says who may use the role; the permission policy says what it may do.
- **Compared to what I know:** a database link with no stored password, where the remote side names exactly who may connect.
- **Gotcha:** the external ID stops another Snowflake customer from using our role (the "confused deputy" problem). `CREATE OR REPLACE` on the integration changes it.
- **Docs:** https://docs.snowflake.com/en/user-guide/data-load-s3-config-storage-integration

### COPY INTO
- **Concept:** bulk-loads files from a stage and remembers which ones it loaded, so a re-run skips them. `ON_ERROR = SKIP_FILE` rejects a bad file whole.
- **Compared to what I know:** an Informatica flat-file session. `LOAD_AUDIT` is the session log with its reject counts.
- **Gotcha:** `INCLUDE_METADATA` requires `ERROR_ON_COLUMN_COUNT_MISMATCH = FALSE`. A cut-off row is still rejected: we tested it.
- **Docs:** https://docs.snowflake.com/en/sql-reference/sql/copy-into-table

### Future grants
- **Concept:** `GRANT SELECT ON FUTURE TABLES` applies to tables that don't exist yet, so a table dbt rebuilds stays readable.
- **Compared to what I know:** in Oracle I would re-run the grants after recreating a table.
- **Gotcha:** for the same object type, future grants on a schema override those on its database.
- **Docs:** https://docs.snowflake.com/en/sql-reference/sql/grant-privilege

### Terraform
- **Concept:** files describe the AWS resources we want, `plan` shows the difference from what exists, and `apply` makes the change. The state file records what Terraform manages.
- **Compared to what I know:** a deployment script that works out its own ALTER statements and shows them before running.
- **Docs:** https://developer.hashicorp.com/terraform/intro

### S3 ETags
- **Concept:** for a file sent in one request with default encryption, the ETag is its MD5, so we can skip unchanged files.
- **Gotcha:** multipart uploads get a different kind of ETag, which is why the uploader uses `put_object`.
- **Docs:** https://docs.aws.amazon.com/AmazonS3/latest/API/API_Object.html

## 2026-12-19: Phase 3: ingestion with dlt

### dlt sources, resources and pipelines
- **Concept:** a resource yields rows for one table, a source groups resources, and a pipeline loads them into a destination in three steps: extract, normalize (work out types, write files) and load.
- **Compared to what I know:** a source qualifier, a mapping and a target connection in Informatica, with the target table created and altered for you.
- **Docs:** https://dlthub.com/docs/general-usage/resource

### Incremental state
- **Concept:** per table, dlt stores the highest `updated_at` loaded. The next run reads `WHERE updated_at >= <that value>` and drops the boundary rows it already has, so a new row with the same timestamp is not missed.
- **Where:** `~/.dlt/pipelines/<name>/` locally and `_DLT_PIPELINE_STATE` in Snowflake. We delete the local copy on every run and restore from Snowflake.
- **Compared to what I know:** `$$LastRunDate` in a parameter file. There I updated the file after the session, and the file and the target could disagree. Here the value travels with the data and counts only if the load completed. It is also the highest value *seen*, not the time of the run, so clock differences don't matter.
- **Gotcha:** after a failed load, dlt's next run only finishes the leftovers and exits without reading new data.
- **Docs:** https://dlthub.com/docs/general-usage/incremental-loading · https://dlthub.com/docs/general-usage/state

### Merge write disposition
- **Concept:** dlt loads the batch into a staging table, deletes the target rows with the same keys and inserts the batch.
- **Compared to what I know:** the result of a `MERGE` or an Update Strategy with "update else insert". It is written as DELETE + INSERT, so whole rows are replaced.
- **Gotcha:** with only `order_id` as the key of `order_items`, orders with several items would lose rows. The key must be the real one.
- **Docs:** https://dlthub.com/docs/general-usage/merge-loading

### Columns and tables dlt adds
- `_DLT_LOAD_ID` (which load wrote the row) and `_DLT_ID` (unique row id) on every table.
- `_DLT_LOADS` (one row per completed load), `_DLT_PIPELINE_STATE` (the cursors) and `_DLT_VERSION` (schema history).
- **Compared to what I know:** `_DLT_LOAD_ID` is a batch or workflow run ID column; `_DLT_LOADS` is like the repository's session run table.
- **Docs:** https://dlthub.com/docs/general-usage/destination-tables

### Testing a pipeline with fakes
- **Concept:** the tests run the real dlt engine, but a SQLite file plays Postgres and a DuckDB file plays Snowflake, so CI needs no account.
- **Gotcha:** this proves our logic, not Snowflake's SQL or permissions. Those were checked with a real load.
- **Docs:** https://dlthub.com/docs/dlt-ecosystem/destinations/duckdb
