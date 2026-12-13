.PHONY: all build workbench-build registry-build up down docs repo-map file-architecture \
	workbench-lint workbench-test backend-test frontend-build server-up server-down

REPOMIX_VERSION ?= 1.18.0
COMPOSE_ENV := $(or $(wildcard deploy/.env),$(wildcard registry/.env),deploy/.env)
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

workbench-lint:
	uv --directory workbench run ruff check .

workbench-test:
	uv --directory workbench run pytest

backend-test:
	uv --directory backend run --locked pytest

frontend-build:
	cd frontend && npm run build

# LLM-facing repository map: generated on demand and gitignored to avoid commit churn
repo-map:
	npx --yes repomix@$(REPOMIX_VERSION)

# Human-facing repository map: generated from the filesystem and module purpose docstrings
file-architecture:
	python3 scripts/generate_file_architecture.py

docs: repo-map file-architecture
