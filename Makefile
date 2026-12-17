.PHONY: help install up down test lint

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
