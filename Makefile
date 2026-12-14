.PHONY: up down logs test lint loop

# Needs a filled-in .env (copy .env.example). See docs/runbook.md before the first `make up`.
up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f --tail=100

test:
	uv run pytest -q

lint:
	uv run ruff check src tests dags
	uv run ruff format --check src tests dags

# The whole loop for one day without Airflow: make loop DS=2026-12-14 [SKIP_CRAWL=1]
loop:
	SKIP_CRAWL=$(SKIP_CRAWL) infra/daily/run-loop.sh $(DS)
