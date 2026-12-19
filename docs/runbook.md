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

## Scheduled jobs
<!-- DAG name | schedule | what it does | owner -->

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

## Backfills and reruns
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
