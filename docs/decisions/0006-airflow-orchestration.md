# 0006: Airflow runs the pipeline as two DAGs linked by an Asset

- **Status:** accepted
- **Date:** 2026-12-21

## Context
The daily steps were make targets run by hand in the right order. The shop's dates are 2016-2018, so
Airflow's run date can't choose the day. The customer snapshot records one address change per run, so days
must be processed one at a time and in order.

## Decision
- **Astro Runtime 3.3-14 (Airflow 3.3.2), Python 3.12.** Runtime 3.4 has no Python 3.12 image, and local and CI use 3.12.
- **Two Python environments in one image.** Airflow and Cosmos use the image's Python. dbt, dlt and the loaders
  use `/opt/pipeline-venv`, built by `uv sync --locked` from the repo's `uv.lock`. Tasks start it as a process.
- **Two DAGs.** `simulate_shop_day` stands in for the real world (a day of business happens);
  `daily_pipeline` is the part a real company would run. The `shop_day` Asset links them and carries the date.
- **`shop.day_runs` decides the day.** A run claims the day after the last replayed one, and a retried or cleared
  run gets the same day back. A new run is skipped until the previous day has finished `daily_pipeline`.
- **Cosmos: one task per model, then its tests.** It reads `manifest.json` from `dbt parse` and reuses
  `dbt/profiles.yml`. Tests on two models run once both are built (`should_detach_multiple_parents_tests`).
- **Containers run as the user's own id,** so they can read a private key that only the user can read.
  Keys are mounted read-only and never copied.
- **FX freshness reads the last successful `load_fx`,** not the newest row: a run that finds no new rate adds no row.
- **Failures are saved as JSON** (`airflow/failures/`) with the end of the task's log, for the triage agent.

## Alternatives considered
- **One DAG:** simpler, but mixes the simulation with the pipeline, and there would be no event to react to.
- **Mapping Airflow's run date to a shop day:** a missed or repeated run would skip or repeat a shop day.
- **Installing dbt in Airflow's own Python:** their dependencies conflict, and versions would drift from `uv.lock`.
- **One `dbt build` task:** faster (dbt parses once), but a failure shows as one red box, and a retry repeats everything.
- **Joining the shop database's Docker network:** Airflow's own database is also called `postgres`, so the name
  would be ambiguous. The containers use `host.docker.internal` instead.

## Consequences
- Every dbt task starts dbt again, so a run takes longer than `make dbt-build`. `max_active_tasks=3` limits memory.
- Tests that span two models no longer stop the models downstream of them. They still stop `qa` and everything after it.
- After changing a dbt model, run `make dbt-parse`: Cosmos draws the DAG from the manifest.
- After changing `uv.lock` or `airflow/requirements.txt`, run `make airflow-up` to rebuild the image.
- The settings are for one machine (LocalExecutor, no login on the UI, which only listens on localhost).
- Measured on 2026-12-22 over seven shop days (2018-01-11 to 2018-01-17): 5.5 to 8 minutes per day against about
  45 seconds for `make dbt-build`, and WSL peaked at 3.9 GB. Nine customers moved in `replay_log`, and the
  snapshot recorded exactly nine new address versions.
