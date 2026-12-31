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

## 2026-12-21: Phase 4: dbt

Compiled SQL for every pattern, next to the hand-written version: [dbt-patterns.md](dbt-patterns.md).

### source() and ref()
- **Concept:** `{{ source('shop', 'orders') }}` names a table dbt didn't build (declared in a sources YAML); `{{ ref('stg_shop__orders') }}` names a model. Both compile to the full `DATABASE.SCHEMA.TABLE`, and dbt reads them to work out the build order (the DAG).
- **Compared to what I know:** the links between sessions in an Informatica workflow, except dbt derives them from the SQL instead of me drawing them.
- **Gotcha:** never hard-code `ANALYTICS.STAGING.x` in a model. dbt then can't see the dependency and may build it in the wrong order.
- **Docs:** https://docs.getdbt.com/reference/dbt-jinja-functions/ref · https://docs.getdbt.com/docs/build/sources

### Materializations
- **Concept:** how a model's SELECT is stored. `view` = `CREATE OR REPLACE VIEW`; `table` = `CREATE OR REPLACE TRANSIENT TABLE ... AS`; `incremental` = build once, then `MERGE` only the new rows; `ephemeral` = inlined as a CTE, never stored. We use views for staging and intermediate, tables for dims, incremental for facts.
- **Compared to what I know:** view vs. truncate-and-load vs. a delta mapping with a MERGE, chosen with one config line instead of a separate mapping each.
- **Gotcha:** dbt-snowflake makes tables **transient** by default (no Fail-safe). That's fine for anything rebuildable; we switched it off for the snapshot.
- **Docs:** https://docs.getdbt.com/docs/build/materializations · https://docs.getdbt.com/reference/resource-configs/snowflake-configs

### Incremental models
- **Concept:** `is_incremental()` is true when the table exists and `--full-refresh` isn't set. Inside it, `{{ this }}` is the model's own table, so the watermark is `MAX(updated_at)` read from the target. dbt stages the SELECT in a temporary view and MERGEs it on `unique_key`.
- **Compared to what I know:** the `$$LastRunDate` delta mapping plus a MERGE, but the watermark lives in the data, so a failed run can't advance it.
- **Gotchas:** (1) the source of a MERGE must have one row per key, or you get "Duplicate row detected". (2) A row that carries attributes of another table (an item carrying its order's status) must take the later of the two `updated_at`s. (3) Never mix two clocks in one `MAX`.
- **Docs:** https://docs.getdbt.com/docs/build/incremental-models

### Snapshots (SCD Type 2)
- **Concept:** a snapshot compares a query with the stored current versions, closes the changed ones (`dbt_valid_to`) and inserts new versions, all in one MERGE keyed on `dbt_scd_id`. `strategy: timestamp` detects change with one column; `check` compares a list of columns.
- **Compared to what I know:** the Informatica SCD2 wizard (Lookup, Router, two Update Strategies), or an UPDATE-then-INSERT PL/SQL procedure.
- **Gotcha:** snapshot history can't be rebuilt. It gets its own schema, Fail-safe, and must run after every load, or two moves between runs collapse into one.
- **Docs:** https://docs.getdbt.com/docs/build/snapshots

### Tests: generic, singular, unit
- **Concept:** a **generic** test (`unique`, `not_null`, `relationships`, `accepted_values`, or dbt_utils ones) is declared in YAML and compiles to a SELECT of the failing rows: zero rows = pass. A **singular** test is a SELECT you write in `tests/`. A **unit** test feeds a model hand-made input rows and compares its output with expected rows, so it checks logic, not data.
- **Compared to what I know:** the duplicate and orphan reconciliation queries I ran after loads, now run on every build. Snowflake doesn't enforce PK or FK constraints; these tests do.
- **Gotcha:** `severity: warn` reports without failing (our 551 orders without items). `dbt build` skips everything downstream of a failed test, which is what we want.
- **Docs:** https://docs.getdbt.com/docs/build/data-tests · https://docs.getdbt.com/docs/build/unit-tests

### Source freshness
- **Concept:** `dbt source freshness` runs `MAX(loaded_at_field)` per source and compares it with now, against `warn_after` / `error_after`.
- **Gotcha:** measure **load** time, not business time. Our business dates end in 2018, so a freshness check on them would always fail. `_dlt_load_id` is Unix seconds as text: `TO_TIMESTAMP_LTZ(SPLIT_PART(_dlt_load_id, '.', 1)::NUMBER)`.
- **Docs:** https://docs.getdbt.com/reference/resource-properties/freshness

### Custom schema names, persist_docs, exposures
- **generate_schema_name:** dbt names schemas `<target>_<custom>` by default; our override uses the custom name exactly. https://docs.getdbt.com/docs/build/custom-schemas
- **persist_docs:** writes YAML descriptions into Snowflake `COMMENT`s, which Power BI and the ask-data app can read. https://docs.getdbt.com/reference/resource-configs/persist_docs
- **Exposures:** record who uses which models; `dbt ls --select +exposure:power_bi_sales` lists all a dashboard depends on. https://docs.getdbt.com/docs/build/exposures

### QA: "zero missing keys" can be hiding a fill
- **Lesson:** a passing `not_null` / `relationships` test says nothing about **why** it passes. Our zero missing
  customer keys were partly produced by the 1900 stretch, and 94 of those orders got the wrong address.
- **How to check:** list every place SQL can drop rows (inner joins, QUALIFY, WHERE) or fill values (COALESCE,
  defaults, stretched validity) and measure each against RAW. Then flag fills in a column
  (`is_customer_address_inferred`, `is_fx_rate_carried_forward`) so consumers can see them.

### Gaps and islands; a frozen incremental model
- **Concept:** `LAG()` over each person's rows marks where the address changes; each change starts a version.
- **Frozen model:** `materialized='incremental'` + `{% if is_incremental() %} AND FALSE {% endif %}` + `full_refresh=false`
  is computed once and never again, a hand-made snapshot for history that can't be recomputed.
- **Unit-testing an incremental model:** dbt requires `overrides: macros: {is_incremental: true|false}`, and in
  incremental mode an input for `this`. Give `this` as `format: sql` with typed columns; otherwise dbt reads the
  types from the real table, which doesn't exist on a first build.
- **Docs:** https://docs.getdbt.com/reference/resource-configs/full_refresh · https://docs.getdbt.com/docs/build/unit-tests

## 2026-12-21: Phase 5: Airflow

### DAG, task, operator, DAG run
- **Concept:** a DAG is a Python file that describes tasks and their order. An operator is a task type
  (`BashOperator` runs a command). A DAG run is one execution; each task in it has a state and its own log.
- **Compared to what I know:** a DAG is an Informatica workflow, a task is a session, an operator is a task type,
  and a DAG run is one workflow run in the Workflow Monitor.
- **Gotcha:** the file is re-imported every few seconds to look for changes. Code outside a task must be quick.
- **Docs:** https://airflow.apache.org/docs/apache-airflow/stable/core-concepts/dags.html

### Scheduler, DAG processor, API server, triggerer
- **Concept:** the DAG processor reads the files, the scheduler starts tasks that are due, the API server is the UI
  and API, the triggerer watches deferred tasks. With `LocalExecutor`, tasks run inside the scheduler's container.
- **Compared to what I know:** Integration Service (scheduler), Repository Service (metadata database), Workflow Monitor (UI).
- **Docs:** https://airflow.apache.org/docs/apache-airflow/stable/core-concepts/overview.html

### Assets
- **Concept:** a named piece of data. A task with `outlets=[asset]` records an event when it succeeds, and a DAG with
  `schedule=[asset]` starts on that event. The event can carry data (`extra`): ours carries the shop day.
- **Compared to what I know:** an indicator file or an event-wait task between two workflows, without the file.
- **Docs:** https://airflow.apache.org/docs/apache-airflow/stable/authoring-and-scheduling/asset-scheduling.html

### Sensors
- **Concept:** a task that waits for something. `FileSensor` checks for a file every 30 s. In `reschedule` mode it gives up
  its slot between checks; in `poke` mode it holds it.
- **Compared to what I know:** the Informatica Event-Wait task on a file watch.
- **Docs:** https://airflow.apache.org/docs/apache-airflow-providers-standard/stable/sensors/file.html

### XCom and templates
- **Concept:** an XCom is a small value one task leaves for another. `{{ ti.xcom_pull(task_ids='...') }}` is filled in
  just before the task runs.
- **Compared to what I know:** a workflow variable set by one session and read by the next.
- **Gotcha:** for a date or a file name, never for data.
- **Docs:** https://airflow.apache.org/docs/apache-airflow/stable/core-concepts/xcoms.html

### Catchup, max_active_runs, retries, callbacks
- **Concept:** `catchup=False` doesn't create the runs that were missed. `max_active_runs=1` keeps runs one after another.
  `on_failure_callback` is a function called after the last retry fails.
- **Compared to what I know:** "recovery strategy: restart task" and an on-failure email, set once in `default_args`.
- **Gotcha:** a retry repeats the whole task, so every task must be safe to run twice (MERGE, COPY's load history, our claims table).
- **Docs:** https://airflow.apache.org/docs/apache-airflow/stable/core-concepts/tasks.html

### Cosmos
- **Concept:** reads dbt's manifest and makes one Airflow task per model, plus a test task, in `ref()` order.
- **Gotcha:** a test on two models belongs to both. By default it runs after the first one, and compares new data
  with old. `should_detach_multiple_parents_tests=True` makes it wait for both.
- **Docs:** https://astronomer.github.io/astronomer-cosmos/

### Unpausing a DAG can start a run at once
- **Lesson:** `catchup=False` skips old missed runs, but not the latest one. Unpausing `simulate_shop_day` at 04:16 UTC
  immediately started the run due at 00:00 that day.
- **How to handle it:** check settings and take any baseline **before** unpausing, not in the same command.
- **Docs:** https://airflow.apache.org/docs/apache-airflow/stable/core-concepts/dag-run.html#catchup

### Equal row counts don't prove a rerun changed nothing
- **Lesson:** after rerunning 2018-01-17 every row count matched, but `HASH_AGG(*)` of `dim_customers` and `dim_sellers` didn't.
  `AVG` over `FLOAT` adds rows in a varying order, so the last digits of the coordinates changed. Rounding to 6 decimals fixed it.
- **How to check:** compare `SELECT HASH_AGG(*)` before and after; it ignores row order.
- **Docs:** https://docs.snowflake.com/en/sql-reference/functions/hash_agg

## 2026-12-22: Phase 6: partner data product

### Secure views
- **Concept:** a view whose definition is hidden from its readers, and whose filters always run before anything the reader
  adds, so a clever WHERE clause can't reveal hidden rows through errors or timing. Sharing normally requires it.
- **Gotcha:** the optimizer has less freedom, so they can be slower. Use them for privacy, not by default.
- **Docs:** https://docs.snowflake.com/en/user-guide/views-secure

### Data shares and reader accounts
- **Concept:** a share is a named list of grants to another account. The consumer queries our live objects and nothing is copied.
  A reader account is one we create and pay for, for a partner without Snowflake.
- **Compared to what I know:** replaces the nightly Informatica extract and SFTP. Closest in Oracle: a database link to a view.
- **Gotcha:** a view that reads another database needs `REFERENCE_USAGE` on it, granted before the view. And our resource
  monitor doesn't cover the reader account's warehouses.
- **Docs:** https://docs.snowflake.com/en/user-guide/data-sharing-intro

### Row access policies, compared with Oracle VPD
- **Concept:** a schema object with a TRUE/FALSE expression, attached to a table or view. Snowflake runs it for every row of
  every query, whoever asks.
- **Compared to what I know:** the same purpose as VPD (`DBMS_RLS.ADD_POLICY`). VPD calls a PL/SQL function that returns the
  text of a WHERE clause, often using `SYS_CONTEXT`. Here the rule is an expression that can look up a mapping table, and
  `CURRENT_ACCOUNT()` or `CURRENT_ROLE()` play the part of the context.
- **Gotcha:** it also binds the owner; there is no `EXEMPT ACCESS POLICY` privilege. dbt's tests would have checked zero
  rows and passed, so TRANSFORMER has its own entitlement, and one test fails if rows go missing.
- **Gotcha:** `CURRENT_ROLE()` is NULL in a consumer account. Check the account instead.
- **Gotcha:** `SIMULATED_DATA_SHARING_CONSUMER` only works when the running role owns the view and its policies; otherwise
  error 003060. The rehearsal used one owner for everything and missed it. Rehearse with the real owners.
- **Docs:** https://docs.snowflake.com/en/user-guide/security-row-intro

### Masking policies
- **Concept:** a function on a column that decides, per query, whether to show the value or something else.
- **Compared to what I know:** Oracle Data Redaction.
- **Gotcha:** `CREATE OR REPLACE VIEW` drops policies, and dbt runs it daily. Both policies are in the CREATE statement itself.
- **Docs:** https://docs.snowflake.com/en/user-guide/security-column-intro

### Suppressing small groups (k-anonymity)
- **Concept:** publish a group only if it has at least k members, so no row points to one person.
- **Gotcha:** every view of the same data must follow the rule, or one can be used to rebuild what the other hides.
- **Docs:** https://en.wikipedia.org/wiki/K-anonymity

## 2026-12-30: Phase 7: Power BI

### Import mode and the semantic model
- **Concept:** Import copies the tables into Power BI's compressed column store; DirectQuery sends SQL for every click. The semantic
  model is the tables, relationships and measures that every page shares.
- **Compared to what I know:** a truncate-and-load into a reporting mart, with the refresh as the session run.
- **Docs:** https://learn.microsoft.com/en-us/power-bi/connect-data/service-dataset-modes-understand

### Relationships and the SCD2 dimension
- **Concept:** filters flow from the one side to the many side. dbt did the date-range join and stored `customer_sk`, so a plain
  relationship gives the address at order time. A second table with current rows gives the address today.
- **Gotcha:** Auto date/time adds a hidden date table per date column. Switch it off when you have your own.
- **Docs:** https://learn.microsoft.com/en-us/power-bi/guidance/star-schema

### Measures and filter context
- **Concept:** a measure is an aggregate evaluated for whatever is selected. `CALCULATE` changes the filters, `KEEPFILTERS` adds to them,
  `TREATAS` applies one table's values as a filter on another.
- **Compared to what I know:** a saved `SELECT SUM(...)` whose WHERE and GROUP BY come from the chart.
- **Gotcha:** in DAX, `BLANK() = FALSE()` is true. In SQL, `NULL = FALSE` is never true. Without a check, undelivered orders look on time.
- **Docs:** https://learn.microsoft.com/en-us/dax/calculate-function-dax

### Power BI Projects
- **Concept:** `.pbip` saves the model (TMDL) and the pages (JSON) as text, so Git can show what changed.
- **Gotcha:** the files are read when Desktop opens and overwritten when it saves, so never edit them while it is open.
- **Docs:** https://learn.microsoft.com/en-us/power-bi/developer/projects/projects-overview

## 2026-12-30: Phase 8: AI layer

### Grounding
- **Concept:** give the model the facts it needs with each question (table and column descriptions, metric definitions), and allow
  only what the query returned. It doesn't learn our data; it reads it every time.
- **Compared to what I know:** the source-to-target mapping document that a developer reads before writing a mapping.
- **Docs:** https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/reduce-hallucinations

### Parsing SQL instead of searching it for bad words
- **Concept:** sqlglot turns SQL into a tree. The guard walks it: which statement, which tables, which functions, which columns.
- **Compared to what I know:** what Oracle's parser does before it runs anything. A text search for "DELETE" would stop a harmless
  string and miss a function with side effects.
- **Gotcha:** an allow-list is safe when something new appears; a block-list isn't.
- **Docs:** https://sqlglot.com/sqlglot.html

### Structured outputs
- **Concept:** the API must answer in a given JSON shape, so `verdict` is always one of three words and code can act on it.
- **Compared to what I know:** a typed target table instead of a free-text file.
- **Docs:** https://platform.claude.com/docs/en/build-with-claude/structured-outputs

### Writer and reviewer
- **Concept:** a second call with another task checks the first. It knows meaning; code checks what must be exact.
- **Compared to what I know:** four-eyes review before a release, plus the automated tests.
- **Docs:** https://www.anthropic.com/engineering/building-effective-agents

### Prompt injection
- **Concept:** text in the data that tries to give the model orders. We mark results as data, but the real protection is that the
  model can't do anything: it has no tools, and code checks its text.
- **Compared to what I know:** SQL injection. There, bind variables separate code from data. A prompt has no bind variables.
- **Docs:** https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/mitigate-jailbreaks

### Prompt caching
- **Concept:** the unchanged start of a prompt is stored for 5 minutes and read back at a tenth of the price. So the table
  descriptions come first and the question last.
- **Compared to what I know:** a shared cursor: the same text is reused, one different character is a new entry.
- **Docs:** https://platform.claude.com/docs/en/build-with-claude/prompt-caching

### Evaluation set
- **Concept:** fixed questions with expected results, run after every change of prompt or model. It is the regression test of
  something that doesn't give the same text twice.
- **Compared to what I know:** the QA script that compares RAW with the marts.
- **Docs:** https://platform.claude.com/docs/en/test-and-evaluate/develop-tests

### MCP
- **Concept:** a standard plug between AI apps and tools. We write one server, and Claude Desktop and Claude Code can both use it.
- **Compared to what I know:** ODBC for AI apps: one driver, many clients.
- **Docs:** https://modelcontextprotocol.io/docs/getting-started/intro
