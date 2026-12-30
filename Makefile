.PHONY: help install up down test lint load-pg reset-pg replay fx profile review-history upload-s3 load-raw load-shop load-fx tf-plan dbt-deps dbt-parse dbt-lint dbt-build dbt-snapshot dbt-freshness dbt-docs qa airflow-prepare airflow-up airflow-down airflow-parse pbi-sync ask ask-eval digest triage mcp

help:  ## Show available commands
	@grep -E '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-16s %s\n", $$1, $$2}'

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
	SNOWFLAKE_PRIVATE_KEY_PATH=/dev/null \
	PARTNER_HASH_SALT=offline-dummy-salt-never-used-for-real-keys DBT_SEND_ANONYMOUS_USAGE_STATS=false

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

dbt-docs: dbt-deps  ## Generate the docs site and serve it on http://localhost:8081
	$(DBT) docs generate $(DBT_DIRS)
	$(DBT) docs serve $(DBT_DIRS) --port 8081

qa:  ## Check the marts against RAW in Snowflake (run after dbt-build); fails on any mismatch
	uv run python -m tests.qa.phase4_checks

# Astro commands run inside airflow/. HOST_UID makes the containers run as you (see the Dockerfile).
ASTRO = cd airflow && HOST_UID=$$(id -u) astro dev

airflow-prepare: dbt-parse  ## Copy what the Airflow image needs into airflow/ (gitignored copies)
	cp pyproject.toml uv.lock airflow/
	rm -rf airflow/.build && mkdir -p airflow/.build/dbt/target airflow/failures landing/reviews
	cp -r dbt/dbt_project.yml dbt/profiles.yml dbt/models dbt/snapshots dbt/macros dbt/tests airflow/.build/dbt/
	cp dbt/target/manifest.json airflow/.build/dbt/target/

airflow-up: up airflow-prepare  ## Build and start Airflow on http://localhost:8080 (DAGs start paused)
	uv run --env-file .env -- sh -c '$(ASTRO) start --env ../.env --no-browser --no-proxy --wait 5m'

airflow-down:  ## Stop Airflow (run history stays in its database)
	uv run --env-file .env -- sh -c '$(ASTRO) stop'

airflow-parse: airflow-prepare  ## Import every DAG and run the DAG tests in Docker (no Snowflake, no .env)
	$(ASTRO) parse
	$(ASTRO) pytest

# Where Power BI Desktop saves the project on Windows, as WSL sees it.
PBI_DIR ?= /mnt/c/pbi/bi-ai-pipeline

pbi-sync:  ## Copy the Power BI project from Windows into powerbi/, without its data or our account address
	@test -d "$(PBI_DIR)/olist_sales.SemanticModel" || (echo "No olist_sales project in $(PBI_DIR): save it there as .pbip" && exit 1)
	rsync -rt --delete --exclude='.pbi/' --exclude='DAXQueries/' --exclude='TMDLScripts/' "$(PBI_DIR)/olist_sales.SemanticModel" "$(PBI_DIR)/olist_sales.Report" "$(PBI_DIR)/olist_sales.pbip" powerbi/
	find powerbi/olist_sales.* -type f \( -name '*.tmdl' -o -name '*.json' \) -exec sed -i -E 's/[A-Za-z0-9_.-]+\.snowflakecomputing\.com/<account>.snowflakecomputing.com/g' {} +

ask:  ## Open the Ask-the-data app on http://localhost:8501
	uv run streamlit run apps/ask_data/app.py --server.address localhost --browser.gatherUsageStats false

ask-eval:  ## Ask the 25 evaluation questions (costs money, stops at $1): make ask-eval [ONLY="q01 q07"]
	uv run python -m apps.ask_data.eval.run $(if $(ONLY),--only $(ONLY))

digest:  ## Print the daily digest without posting it: make digest DATE=2018-01-18
	@test -n "$(DATE)" || (echo "Usage: make digest DATE=YYYY-MM-DD" && exit 1)
	uv run python -m apps.digest.digest --date $(DATE) --dry-run

triage:  ## Explain the newest failure report without posting it
	uv run python -m agents.triage.triage "$$(ls -t airflow/failures/*.json | head -1)" --dry-run

mcp:  ## Run the MCP server by hand (Claude Desktop starts it by itself, see mcp_server/README.md)
	uv run python -m mcp_server.server
