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

## Backfills and reruns
- **Re-run the latest replayed day:** `make replay DATE=<that day>`. It is idempotent: the
  database is unchanged and the reviews file is rewritten.
- **Replay a range:** `make replay DATE=<next day> TO=<end day>`. It stops at the first failure.
  Every finished day is committed, so continue from the next day.
- **Go back in time:** not possible in place. Run `make reset-pg`, then replay up to the target day.
  `replay_log` refuses to go backwards because that would undo later status changes.

## Contacts and escalation
<!-- Who owns what. -->
