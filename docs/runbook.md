# Runbook

How to operate and recover the platform.

## Local environment
| Task | Command |
|------|---------|
| Install | `make install` |
| Start Postgres | `make up` |
| Stop Postgres | `make down` |
| Reset Postgres data | `docker compose down -v` (deletes the `pgdata` volume) |
| Lint / test | `make lint` / `make test` |
| Initial load of `shop` (orders before 2018-01-01) | `make load-pg` (or `make load-pg CUTOFF=2017-06-01`) |
| Replay one day / a range | `make replay DATE=2018-01-01` / `make replay DATE=2018-01-01 TO=2018-01-31` |
| Where is the replay? | `SELECT * FROM shop.replay_log ORDER BY replay_date DESC LIMIT 5;` |
| Start the shop over | `make reset-pg` (drops schema `shop`, reloads; replayed days are lost) |
| Fetch exchange rates | `make fx START=2018-01-01 END=2018-01-31` |
| Refresh the data profile | `make profile` (writes docs/data-profile.md) |

## Loading files into Snowflake
| Task | How |
|------|-----|
| Load new files | `make upload-s3 && make load-raw` |
| What was loaded? | `SELECT * FROM RAW.AUDIT.LOAD_AUDIT ORDER BY RECORDED_AT DESC LIMIT 50;` |
| What failed? | the same query with `WHERE STATUS <> 'LOADED'` |
| Check the setup | `infra/snowflake/99_verify.sql` in Snowsight, one statement at a time |
| Change AWS | edit `infra/aws/`, `make tf-plan`, then `terraform -chdir=infra/aws apply` |
| Rotate the service user's key | run the `ALTER USER` in `infra/snowflake/04` with the new public key |

## Loading Postgres and exchange rates with dlt
| Task | How |
|------|-----|
| Load changed shop rows | `make load-shop` |
| Load new exchange rates | `make load-fx` (or `make load-fx END=2018-06-30`) |
| How did the runs go? | `SELECT * FROM RAW.AUDIT.PIPELINE_RUNS ORDER BY STARTED_AT DESC LIMIT 20;` |
| Which load wrote a row? | join its `_DLT_LOAD_ID` to `LOAD_ID` in `RAW.SHOP._DLT_LOADS` |
| Reload the shop from scratch | `make load-shop FULL=1` (drops the RAW.SHOP tables and the cursor first) |
| Clear dlt's old staged files | as LOADER: `REMOVE @RAW.SHOP_STAGING.%ORDERS;` and the same for the other tables |

## Transforming with dbt
| Task | How |
|------|-----|
| Build and test everything | `make dbt-build` (staging, snapshot, marts, all tests) |
| Build one model and what depends on it | `make dbt-build SELECT=fct_orders+` |
| Rebuild the incremental facts from scratch | `make dbt-build FULL=1` (also after deletes or a change of `lookback_days`) |
| Record new customer address versions only | `make dbt-snapshot` |
| Was RAW loaded recently? | `make dbt-freshness` (warn after 26 h, error after 50 h) |
| Browse models, columns and lineage | `make dbt-docs`, then open http://localhost:8081 |
| Check the project without Snowflake | `make dbt-parse && make dbt-lint` (what CI runs) |
| See the SQL dbt ran | `dbt/target/run/` (DDL and MERGEs), `dbt/target/compiled/` (SELECTs), `dbt/logs/dbt.log` |
| Look at a failed test's rows | copy the SQL from `dbt/target/compiled/.../<test>.sql` into Snowsight |
| Check the marts against RAW | `make qa` (21 checks: rows, money, people, missing keys; INFO lines show allowed fills). Exits 1 on a FAIL |
| Order of a daily run | `make load-shop`, `make load-fx`, `make upload-s3 && make load-raw`, then `make dbt-build`, then `make qa` |

## Partner data product
| Task | How |
|------|-----|
| Build and test it | `make dbt-build SELECT=int_partner_deliveries+` (needs `infra/snowflake/10` and `PARTNER_HASH_SALT`) |
| Is the partner's data fresh? | `SELECT MAX(DATA_AS_OF) FROM SHARE.PARTNER.FCT_PARTNER_DELIVERY_MONTHLY;` as TRANSFORMER. The SLA is 30 hours |
| Who may see what? | `SELECT * FROM SHARE.GOVERNANCE.PARTNER_ENTITLEMENTS;` as SYSADMIN |
| Give a partner another state | `INSERT` a row there (see script 12). It applies to the next query; no rebuild |
| Test the access rules | `infra/snowflake/11_partner_access_tests.sql`, after any change to a policy |
| Stop sharing at once | as ACCOUNTADMIN: `ALTER SHARE PARTNER_DELIVERY_SHARE REMOVE ACCOUNTS = <locator>;` |
| What does the reader account cost? | in the reader account: `SHOW RESOURCE MONITORS;` (limit: 2 credits a month, billed to us) |
| Change a policy | `ALTER ROW ACCESS POLICY ... SET BODY -> ...` as SYSADMIN. Script 10 doesn't replace an existing policy |

## Power BI report
| Task | How |
|------|-----|
| Refresh the data | open `C:\pbi\bi-ai-pipeline\olist_sales.pbip`, Home > Refresh, then Ctrl+S |
| Check the numbers | clear every slicer and compare with `powerbi/validation.sql` in Snowsight |
| Put a change in Git | save and close Power BI, then `make pbi-sync && make test` and commit |
| Edit the project files by hand | only while Power BI is closed. It reads them when it opens and overwrites them when it saves |
| Keep a copy with the data | File > Save as > `.pbix`. Git has no data, so this is what still works without Snowflake |
| Rotate the key | new key pair, then the `ALTER USER` in `infra/snowflake/14`, then sign in again in Data source settings |

## Ask-the-data app, digest and MCP server
| Task | How |
|------|-----|
| Open the app | `make ask`, then http://localhost:8501 |
| Is it still right after a change? | `make ask-eval` (paid, stops at $1), or `make ask-eval ONLY="q07 q19"` |
| What did it cost? | `apps/ask_data/.state/calls.jsonl`: model, tokens and dollars per call |
| Why was an answer blocked? | the "Checks" box under it, or `.state/verdicts.jsonl` |
| Turn bad answers into tests | `.state/failed_questions.yml`: write the right SQL, move the entry to `eval/questions.yml` |
| Forget cached answers | delete `apps/ask_data/.state/cache/`. A new dbt build makes old entries unused anyway |
| See the digest without posting it | `make digest DATE=2018-01-18` |
| Use it from Claude Desktop | [mcp_server/README.md](../mcp_server/README.md) |
| Rotate the key | new key pair, then the `ALTER USER` in `infra/snowflake/15` |
| Which queries did it run? | `SELECT * FROM TABLE(INFORMATION_SCHEMA.QUERY_HISTORY_BY_USER('ASKDATA_SVC'));` as ACCOUNTADMIN |

## Scheduled jobs
| DAG | Schedule | What it does | Owner |
|-----|----------|--------------|-------|
| `simulate_shop_day` | daily at 00:00 UTC | Replays the next shop day into Postgres and emits the `shop_day` Asset | data-engineering |
| `daily_pipeline` | when `shop_day` is emitted | Loads the day, builds and tests dbt, runs `qa` and source freshness, marks the day complete, posts the digest to Slack | data-engineering |

| Task | How |
|------|-----|
| Start / stop Airflow | `make airflow-up` / `make airflow-down`; UI on http://localhost:8080. New DAGs start paused |
| Run the next shop day now | trigger `simulate_shop_day`; `daily_pipeline` follows by itself (6-8 minutes). Unpausing it also starts the run due at the last midnight, if that has not run |
| Which day is next, and is one unfinished? | `SELECT * FROM shop.day_runs ORDER BY shop_day DESC LIMIT 5;` (empty `completed_at` = unfinished) |
| Rerun a completed day | in `daily_pipeline`, open the run and choose Clear. The loads merge, so row counts don't change |
| Process a day replayed with `make replay` | trigger `daily_pipeline` with the parameter `shop_day` |
| Check the DAGs without running them | `make airflow-parse` |
| After changing a dbt model | `make dbt-parse`: Cosmos draws the DAG from the manifest |
| After changing `.env`, `uv.lock` or `airflow/Dockerfile` | `make airflow-down && make airflow-up` |

### When a task fails
1. **It retries by itself** twice, 2 minutes apart (`qa` doesn't: the answer would be the same). Wait for red.
2. **Read the alert in Slack:** the triage agent's likely cause, its evidence and a suggested fix. It is a guess by a model
   that saw only the log, and nothing was changed. Compare the evidence with the task's log in the UI, or with the newest file
   in `airflow/failures/`. `make triage` explains that file again.
3. **Fix the cause.** The task name is the make target or the dbt model, so its section below applies.
4. **Clear the failed task** in the UI. It and everything after it run again; finished tasks don't.
5. No new shop day starts until the run finishes: `simulate_shop_day` shows as skipped. That is on purpose.

## Common failures
<!-- Copy this block per failure.
### <Symptom>
- **Where you see it:**
- **Likely cause:**
- **Fix:**
- **Prevent it:**
-->

### pre-commit blocks a commit with "gitleaks has detected secrets"
- **Likely cause:** a key or password was staged.
- **Fix:** unstage the file, move the value to `.env`, reference it via an environment variable.
- **If it was already pushed:** rotate the credential immediately; deleting the commit is not enough.

### Changed POSTGRES_PASSWORD in .env but login fails
- **Likely cause:** the postgres image applies `POSTGRES_PASSWORD` only when it first initializes an empty `pgdata` volume.
- **Fix:** `docker compose down -v` (deletes local data), then `make up`. Or change it in place with `ALTER USER olist PASSWORD '...'`.

### `make replay` fails with "Cannot replay <date>: last replayed day is <date>"
- **Likely cause:** a day was skipped, or the date is earlier than the last replayed day.
- **Fix:** replay the day the error names as next allowed. To restart, run `make reset-pg`.

### `make replay` fails with "replay_log is empty: run `make load-pg` first"
- **Likely cause:** the schema exists but the initial load never ran or failed.
- **Fix:** `make reset-pg`.

### `make load-pg` fails with "shop.orders already has data"
- **Likely cause:** the initial load already ran. The loader refuses to duplicate it.
- **Fix:** to keep the data, do nothing and continue with `make replay`. To start over, run `make reset-pg`.

### `FileNotFoundError: data/olist/...csv`
- **Likely cause:** the Olist dataset hasn't been downloaded. It is gitignored.
- **Fix:** download it from Kaggle (see README) and unzip the 9 CSVs into `data/olist/`.

### `FrankfurterError: ... failed after 4 attempts`
- **Likely cause:** the API is down or rate-limiting. The client already retried with backoff (1 s, 2 s, 4 s).
- **Fix:** wait and re-run; the fetch is read-only and safe to repeat. Check https://frankfurter.dev for status.

### `<NAME> is not set. Add it to .env` or `The config profile () could not be found`
- **Likely cause:** that line is empty or missing in `.env`. An empty `AWS_PROFILE=` gives the second message.
- **Fix:** fill it in (see `.env.example`) and save the file. Use `AWS_PROFILE=default` unless you named a profile.

### `make load-raw` prints `FAILED <table> <file> line <n>` and exits with an error
- **Likely cause:** a broken file: an empty key column, or a row with the wrong number of columns. None of
  its rows were loaded; the other files were.
- **Fix:** correct the file, run `make upload-s3`, then `make load-raw`. COPY retries failed files by itself.

### `Error assuming AWS_ROLE`
- **Likely cause:** the IAM role and the integration don't match, usually because the integration was
  recreated and has a new external ID. Right after an apply, IAM may need a minute.
- **Fix:** run `DESCRIBE INTEGRATION S3_RAW_INT`, copy both values to `terraform.tfvars`, then plan and apply.

### Every warehouse is suspended and won't resume
- **Likely cause:** the resource monitor reached 90% of 30 credits.
- **Fix:** find the cause in `SNOWFLAKE.ACCOUNT_USAGE.WAREHOUSE_METERING_HISTORY` first. Then wait for the next
  month, or raise the quota as ACCOUNTADMIN.

### A warehouse shows no size, or type `ADAPTIVE`
- **Likely cause:** it was created without a type. In December 2026 our account made such warehouses adaptive, although
  the docs give STANDARD as the default. Snowflake then picks the compute per query, so XSMALL isn't guaranteed.
- **Fix:** as the owner, `ALTER WAREHOUSE <name> SET WAREHOUSE_TYPE = 'STANDARD';` then
  `ALTER WAREHOUSE <name> SET WAREHOUSE_SIZE = 'XSMALL' AUTO_SUSPEND = 60 AUTO_RESUME = TRUE;`
- **Prevent it:** name the type in `CREATE WAREHOUSE`, as scripts 02 and 13 do, and check with `SHOW WAREHOUSES`.

### `make load-shop` loads 0 rows after `make reset-pg`
- **Likely cause:** the saved cursor is later than anything in the reset database.
- **Fix:** `make load-shop FULL=1`.

### A run in `PIPELINE_RUNS` is FAILED, or stays RUNNING
- **Likely cause:** `ERROR_MESSAGE` says why it failed. RUNNING long after the start means the process was killed.
- **Fix:** solve the cause and run the same command again. It starts from the last completed load, and
  the merge prevents duplicates.

### dlt fails with `Insufficient privileges to operate on database 'RAW'`
- **Likely cause:** a schema is missing, so dlt tried to create it. LOADER may not.
- **Fix:** run `infra/snowflake/08_pipeline_runs.sql` in Snowsight.

### `dbt build` fails with `Object 'ANALYTICS.SNAPSHOTS' does not exist` or `Insufficient privileges` on SNAPSHOTS
- **Likely cause:** script 09 has not been run, so the snapshot schema is missing. TRANSFORMER may not create schemas.
- **Fix:** run `infra/snowflake/09_dbt_snapshots.sql` in Snowsight.

### `make dbt-freshness` reports `ERROR STALE`
- **Likely cause:** no load in the last 50 hours. Freshness reads load time (`_dlt_load_id`, `_LOADED_AT`), not business dates.
- **Fix:** run the loads (`make load-shop`, `make load-fx`, `make load-raw`). `max_loaded_at` per source is in `dbt/target/sources.json`.

### A MERGE fails with `Duplicate row detected during DML action`
- **Likely cause:** the incremental SELECT returned the same unique key twice, for example a join that fans out.
- **Fix:** find the key with the model's compiled SQL and a `GROUP BY <key> HAVING COUNT(*) > 1`; fix the join. `make dbt-build SELECT=<model> FULL=1` afterwards.

### A fact misses changes, or shows a stale status
- **Likely cause:** a row arrived with an `updated_at` more than `lookback_days` (3) older than the newest row in the fact, or a row was deleted in the source.
- **Fix:** `make dbt-build FULL=1`. For a permanent change, raise `lookback_days` in `dbt/dbt_project.yml`.

### `argument 1 to function GENERATOR needs to be constant`
- **Likely cause:** `ROWCOUNT` was given an expression. Snowflake accepts only a literal number.
- **Fix:** keep the literal in `dbt/macros/calendar_days.sql` and filter with WHERE.

### Warning `accepted_values_fct_orders_is_customer_address_inferred` (WARN 1)
- **What it means:** some orders are older than any address recorded for their customer, so the earliest known
  address was assumed. `1` is the number of distinct failing values (`true`), not rows.
- **How many:** `SELECT COUNT_IF(is_customer_address_inferred) FROM ANALYTICS.MARTS.FCT_ORDERS;` (13 on 2026-12-21).
- **Fix:** none needed; it only grows if the snapshot misses moves. Run `make dbt-build` after every `make load-shop`.

### `make qa` fails on "marts built after the last RAW.SHOP load"
- **Likely cause:** RAW was loaded after the last `make dbt-build`, so the other checks would compare old marts with new RAW.
- **Fix:** `make dbt-build`, then `make qa` again.

### Another `make qa` check FAILs
- **Fix:** read the check's SQL in `tests/qa/phase4_checks.py`, run it in Snowsight, and find the rows behind the difference before changing any model.

### `dbt: No such option '--project-dir'`
- **Likely cause:** the flag came before the command. It must follow it: `dbt build --project-dir dbt`.

### `simulate_shop_day` is skipped
- **Likely cause:** the previous day hasn't finished. The log of `claim_shop_day` names the day and the run.
- **Fix:** fix and clear that day's failed task in `daily_pipeline`, or in `simulate_shop_day` if the replay itself failed.
- **If that run was deleted:** if the day is not in `shop.replay_log`, `DELETE FROM shop.day_runs WHERE shop_day = '<day>'`.
  If it is, trigger `daily_pipeline` with `shop_day` set to that day.

### An Airflow task is killed without an error (`SIGKILL`, exit code 137, "zombie")
- **Likely cause:** WSL ran out of memory.
- **Fix:** lower `max_active_tasks` in `airflow/dags/daily_pipeline.py`, or give WSL more memory: `memory=10GB` under
  `[wsl2]` in `C:\Users\<you>\.wslconfig`, then `wsl --shutdown` in PowerShell.

### `make airflow-up` fails with `AIRFLOW_SNOWFLAKE_KEY_FILE ... Add it to .env`
- **Fix:** add the key's file name (not its path) to `.env`. The file must be in `~/.snowflake`.

### `PARTNER_HASH_SALT must have 32 or more characters`, or `Env var required but not provided: 'PARTNER_HASH_SALT'`
- **Likely cause:** `.env` has no salt.
- **Fix:** put the output of `openssl rand -hex 32` in `.env`, then `make airflow-down && make airflow-up` for Airflow. If one
  existed before, restore the old value: a new salt changes every `delivery_key`.

### A partner view fails with `Row access policy 'SHARE.GOVERNANCE...' does not exist or not authorized`
- **Fix:** run `infra/snowflake/10_partner_policies.sql` in Snowsight.

### `assert_partner_views_agree` fails, or the partner views are empty
- **Likely cause:** the TRANSFORMER row is missing from `PARTNER_ENTITLEMENTS`, so the policy hides rows from dbt too.
- **Fix:** run script 10 again; it adds the row back.

### `assert_partner_policies_attached` or `assert_partner_groups_have_10_orders_and_10_people` fails
- **This is a privacy incident:** the views are already live. Stop sharing first (table above), then investigate.

### Power BI: "We couldn't authenticate you with the credentials provided"
- **Check first:** `LOGIN_HISTORY` for `POWERBI_SVC`. No rows: wrong server address, or the key could not be opened.
  `JWT_TOKEN_INVALID`: the key doesn't match the user. Success: Power BI failed after signing in.
- **Fix for the last case:** clear the saved permission in Data source settings and connect again with role `REPORTER`.

### Power BI: a refresh succeeds but a value is blank
- **Likely cause:** the query returned an error for that cell. The model stores it as blank (`refresh_info` did this when the
  parameter `SnowflakeServer` was missing).
- **Fix:** look at the query's preview in Power Query, fix the error, then refresh that table. A fixed query doesn't reload by itself.

### Power BI: a change made in the project files disappears
- **Likely cause:** Power BI was open and saved its own version over it. Refresh reloads data, not the files.
- **Fix:** close every Power BI window, make the change again, then open the project.

### A setting works in one tool but is empty in another
- **Likely cause:** the setting is in `.env` twice. `uv --env-file` and python-dotenv don't pick the same one.
- **Fix:** keep one line per setting.

### A task failed but no alert came
- **Where you see it:** the end of the failed task's log, "Triage (exit code ...)" or "Triage did not run".
- **Likely cause:** `SLACK_WEBHOOK_URL` is missing or was revoked, or the image is older than the agent.
- **Fix:** correct `.env`, then `make airflow-down && make airflow-up`. `make triage` tests the explanation without posting.

### The alert says "No explanation"
- **Likely cause:** Claude couldn't be reached, the key is wrong, or there is no credit left. The alert is sent anyway.
- **Fix:** read the log as before. The reason is in the alert.

### `daily_digest` failed
- **Likely cause:** the same settings, or `AIRFLOW_ASK_SNOWFLAKE_KEY_FILE`. The day itself is complete: the digest is the last task.
- **Fix:** correct it and clear the task. It has no automatic retry, so that it can't post twice.

### The app says "The spending limit is reached" or answers with an API error
- **Likely cause:** the evaluation's or MCP server's own limit, or the monthly limit in the Claude Console.
- **Fix:** check `.state/calls.jsonl` for an unusual number of calls before raising it.

## Backfills and reruns
- **Rebuild the marts:** `make dbt-build FULL=1`. Safe at any time; it never touches the snapshot.
- **Never drop anything in `ANALYTICS.SNAPSHOTS`:** neither `SNAP_CUSTOMERS` nor `INT_CUSTOMERS__PRE_SNAPSHOT_ADDRESSES`.
  RAW.SHOP has only current addresses, so this history can't be rebuilt. `FULL=1` skips both on purpose.
  Within 7 days of a mistake, `UNDROP TABLE` or Time Travel can restore them.
- **Starting the history over on purpose** (for example after `make reset-pg` and `make load-shop FULL=1`):
  drop both tables in SNAPSHOTS as TRANSFORMER, then `make dbt-build FULL=1`. The pre-snapshot addresses are
  recomputed from whatever RAW holds at that moment, so do it before replaying any moves.
- **Never build `int_customers__pre_snapshot_addresses` with `--empty`:** it would freeze an empty table.
- **Reload a raw table from scratch:** `TRUNCATE TABLE` as LOADER, then `make load-raw`. TRUNCATE also
  clears COPY's memory of loaded files; `DELETE` does not.
- **Files older than 64 days:** COPY's load history has expired, so it may skip them. Set
  `LOAD_UNCERTAIN_FILES = TRUE` for that one COPY, after checking `LOAD_AUDIT` that they weren't loaded.
- **Different replay cutoff:** delete `landing/reviews/*.csv` and the matching S3 files first. Otherwise
  the old and new history files overlap.
- **Re-run the latest replayed day:** `make replay DATE=<that day>`. It is idempotent: the
  database is unchanged and the reviews file is rewritten.
- **Replay a range:** `make replay DATE=<next day> TO=<end day>`. It stops at the first failure.
  Every finished day is committed, so continue from the next day.
- **Go back in time:** not possible in place. Run `make reset-pg`, then replay up to the target day.
  `replay_log` refuses to go backwards because that would undo later status changes.

## Contacts and escalation
<!-- Who owns what. -->
