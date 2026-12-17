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

## Backfills and reruns
<!-- How to reload a date range. -->

## Contacts and escalation
<!-- Who owns what. -->
