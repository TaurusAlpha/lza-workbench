.PHONY: all build dev-setup workbench-build registry-build up down docs repo-map file-architecture \
	workbench-dev backend-dev frontend-dev \
	check workbench-lint workbench-test backend-lint backend-test \
	frontend-typecheck frontend-lint frontend-build frontend-api server-up server-down

REPOMIX_VERSION ?= 1.18.0
COMPOSE_ENV := deploy/.env
COMPOSE := docker compose --env-file ../$(COMPOSE_ENV)

all: build

build: workbench-build registry-build

workbench-build:
	uv --directory workbench build

registry-build: $(COMPOSE_ENV)
	cd deploy && $(COMPOSE) build

deploy/.env:
	@set -euC; umask 077; \
		password=$$(openssl rand -hex 24); token=$$(openssl rand -hex 24); \
		printf 'POSTGRES_PASSWORD=%s\nREGISTRY_ADMIN_TOKEN=%s\n' "$$password" "$$token" > "$@"

up: workbench-build server-up

down: server-down

server-up: registry-build
	cd deploy && $(COMPOSE) up --no-build --wait

server-down:
	cd deploy && $(COMPOSE) down

dev-setup: workbench-dev backend-dev frontend-dev

workbench-dev:
	uv --directory workbench sync --all-groups --all-extras

backend-dev:
	uv --directory backend sync --all-groups --all-extras

frontend-dev:
	npm --prefix frontend ci

check: workbench-lint backend-lint frontend-typecheck frontend-lint

workbench-lint:
	uv --directory workbench run ruff check .

workbench-test:
	uv --directory workbench run pytest

backend-lint:
	uv --directory backend run ruff check .

backend-test:
	@if [ -z "$${REGISTRY_TEST_POSTGRES_URL:-}" ]; then \
		[ -f "$(COMPOSE_ENV)" ] && \
		REGISTRY_TEST_POSTGRES_URL=$$(uv run --no-project --env-file "$(COMPOSE_ENV)" python3 -c \
			'import os; from urllib.parse import quote; \
			password = quote(os.environ["POSTGRES_PASSWORD"], safe=""); \
			port = os.environ.get("POSTGRES_PORT") or "5433"; \
			print(f"postgresql+psycopg://registry:{password}@127.0.0.1:{port}/postgres")' 2>/dev/null) || { \
			printf '%s\n' 'Could not load the test database settings from deploy/.env.' \
				'Run make up, or set REGISTRY_TEST_POSTGRES_URL to a /postgres maintenance URL and run uv --directory backend run pytest.' >&2; \
			exit 1; \
		}; \
		export REGISTRY_TEST_POSTGRES_URL; \
	fi; \
	exec uv --directory backend run pytest

frontend-typecheck:
	npm --prefix frontend run typecheck

frontend-lint:
	npm --prefix frontend run lint

frontend-build:
	cd frontend && npm run build

# Start the server first so the OpenAPI document is available.
frontend-api:
	npm --prefix frontend run generate:api -- http://127.0.0.1:8081/openapi.json

# LLM-facing repository map: generated on demand and gitignored to avoid commit churn
repo-map:
	npx --yes repomix@$(REPOMIX_VERSION)

# Human-facing repository map: generated from the filesystem and module purpose docstrings
file-architecture:
	python3 scripts/generate_file_architecture.py

docs: repo-map file-architecture
