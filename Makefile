.PHONY: help install up down test lint load-pg reset-pg replay fx profile

help:  ## Show available commands
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-10s %s\n", $$1, $$2}'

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
