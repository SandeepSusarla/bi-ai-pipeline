.PHONY: help install up down test lint load-pg reset-pg replay fx profile review-history upload-s3 load-raw load-shop load-fx tf-plan dbt-deps dbt-parse dbt-lint dbt-build dbt-snapshot dbt-freshness dbt-docs qa

help:  ## Show available commands
	@grep -E '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-14s %s\n", $$1, $$2}'

install:  ## Install Python deps and git hooks
	uv sync
	uv run pre-commit install

up:  ## Start local PostgreSQL and wait until healthy
	docker compose up -d --wait

down:  ## Stop containers (data stays in the pgdata volume)
	docker compose down

test:  ## Run pytest
	uv run pytest

lint:  ## Run all pre-commit hooks (ruff, sqlfluff, gitleaks) on every file
	uv run pre-commit run --all-files

load-pg:  ## Initial load of shop schema: orders before CUTOFF (default 2018-01-01)
	uv run python -m ingestion.load_postgres $(if $(CUTOFF),--cutoff $(CUTOFF))

reset-pg:  ## Drop the shop schema and reload it from scratch (deletes replayed days)
	uv run python -m ingestion.load_postgres --reset $(if $(CUTOFF),--cutoff $(CUTOFF))

replay:  ## Replay one day: make replay DATE=2018-01-01 [TO=2018-01-31]
	@test -n "$(DATE)" || (echo "Usage: make replay DATE=YYYY-MM-DD [TO=YYYY-MM-DD]" && exit 1)
	uv run python -m ingestion.replay --date $(DATE) $(if $(TO),--to $(TO))

fx:  ## Print BRL->USD rates: make fx START=2018-01-01 END=2018-01-31
	@test -n "$(START)" -a -n "$(END)" || (echo "Usage: make fx START=YYYY-MM-DD END=YYYY-MM-DD" && exit 1)
	uv run python -m ingestion.frankfurter --start $(START) --end $(END)

profile:  ## Profile all sources and write docs/data-profile.md
	uv run python -m ingestion.profile_sources

review-history:  ## Write the reviews from before CUTOFF to landing/reviews (database untouched)
	uv run python -m ingestion.load_postgres --review-history-only $(if $(CUTOFF),--cutoff $(CUTOFF))

upload-s3:  ## Upload new and changed files to the S3 raw zone
	uv run python -m ingestion.upload_s3

load-raw:  ## COPY new S3 files into Snowflake RAW and write LOAD_AUDIT
	uv run python -m ingestion.load_raw

load-shop:  ## Load changed shop rows into Snowflake RAW.SHOP (FULL=1 drops and reloads)
	uv run python -m ingestion.load_shop $(if $(FULL),--full)

load-fx:  ## Load new BRL->USD rates into Snowflake RAW.FX (END=YYYY-MM-DD to stop earlier)
	uv run python -m ingestion.load_fx $(if $(END),--end $(END))

tf-plan:  ## Show what Terraform would change in AWS (changes nothing)
	terraform -chdir=infra/aws init -input=false
	terraform -chdir=infra/aws plan

# dbt reads no .env of its own, so uv loads it. DBT_OFFLINE fills the profile with dummy values for
# commands that never connect (parse, lint): no .env or Snowflake needed, as in CI.
DBT = uv run --env-file .env dbt
# Flags go after the dbt command (dbt build --project-dir ...), not before it.
DBT_DIRS = --project-dir dbt --profiles-dir dbt
DBT_OFFLINE = SNOWFLAKE_ACCOUNT=offline SNOWFLAKE_USER=offline SNOWFLAKE_WAREHOUSE=offline \
	SNOWFLAKE_PRIVATE_KEY_PATH=/dev/null DBT_SEND_ANONYMOUS_USAGE_STATS=false

dbt-deps:  ## Install dbt packages (dbt_utils) into dbt/dbt_packages
	$(DBT_OFFLINE) uv run dbt deps $(DBT_DIRS)

dbt-parse: dbt-deps  ## Check the dbt project compiles (no Snowflake)
	$(DBT_OFFLINE) uv run dbt parse $(DBT_DIRS) --no-partial-parse

dbt-lint:  ## Lint the dbt models with sqlfluff (no Snowflake)
	cd dbt && uv run sqlfluff lint models macros

dbt-build: dbt-deps  ## Build and test everything in Snowflake (SELECT=... to narrow, FULL=1 to rebuild facts)
	$(DBT) build $(DBT_DIRS) $(if $(SELECT),--select $(SELECT)) $(if $(FULL),--full-refresh)

dbt-snapshot: dbt-deps  ## Record new customer address versions only
	$(DBT) snapshot $(DBT_DIRS)

dbt-freshness:  ## Check when RAW was last loaded
	$(DBT) source freshness $(DBT_DIRS)

dbt-docs: dbt-deps  ## Generate the docs site and serve it on http://localhost:8080
	$(DBT) docs generate $(DBT_DIRS)
	$(DBT) docs serve $(DBT_DIRS) --port 8080

qa:  ## Check the marts against RAW in Snowflake (run after dbt-build); fails on any mismatch
	uv run python -m tests.qa.phase4_checks
