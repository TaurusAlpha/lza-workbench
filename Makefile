.DEFAULT_GOAL := help
.PHONY: help front back up down local docs check reset dev bootstrap-admin

REPOMIX_VERSION ?= 1.18.0
COMPOSE_ENV := deploy/.env
COMPOSE := docker compose --env-file ../$(COMPOSE_ENV)

help:
	@printf '%s\n' \
		'Available targets:' \
		'  make front  Build frontend and rebuild/restart Registry server' \
		'  make back   Rebuild backend and rebuild/restart Registry server' \
		'  make up     Build and start the full Registry stack' \
		'  make bootstrap-admin  Create the administrator interactively' \
		'  make down   Stop the Docker Compose stack (preserves data)' \
		'  make local  Build and reinstall the local lza CLI for this user' \
		'  make docs   Regenerate repository map and architecture docs' \
		'  make check  Run Ruff, import-linter, TypeScript, and ESLint checks' \
		'  make reset  Destroy local Registry DB volume, rotate deploy/.env, rebuild, reinstall CLI' \
		'  make dev    Install dev dependencies for workbench, backend, and frontend'

deploy/.env:
	@set -euC; umask 077; \
		password=$$(openssl rand -hex 24); \
		printf 'POSTGRES_PASSWORD=%s\n' "$$password" > "$@"

front: $(COMPOSE_ENV)
	npm --prefix frontend run build
	cd deploy && $(COMPOSE) up --build --wait server

back: $(COMPOSE_ENV)
	cd deploy && $(COMPOSE) up --build --wait server

up: $(COMPOSE_ENV)
	cd deploy && $(COMPOSE) up --build --wait

down:
	cd deploy && $(COMPOSE) down

local:
	uv --directory workbench build
	uv tool install --force --reinstall ./workbench

docs:
	npx --yes repomix@$(REPOMIX_VERSION)
	python3 scripts/generate_file_architecture.py

check:
	uv --directory workbench run ruff check .
	uv --directory workbench run ruff format --check .
	uv --directory workbench run lint-imports
	uv --directory backend run ruff check .
	uv --directory backend run ruff format --check .
	npm --prefix frontend run typecheck
	npm --prefix frontend run lint

reset:
	@printf '%s\n' \
		'WARNING: This will remove the local Registry PostgreSQL volume (registry Compose project only),' \
		'delete and regenerate deploy/.env credentials, rebuild the stack, and reinstall the local lza CLI.' \
		'Administrator credentials are removed and workers require re-enrollment.' \
		'Unrelated Docker resources, AWS credentials, and customer workspaces will not be touched.'
	@printf 'Type RESET to continue: '; \
	read -r confirm; \
	if [ "$$confirm" != "RESET" ]; then \
		printf 'Aborted.\n' >&2; \
		exit 1; \
	fi
	@if [ -f "$(COMPOSE_ENV)" ]; then \
		(cd deploy && $(COMPOSE) down --volumes --remove-orphans); \
	else \
		POSTGRES_PASSWORD=unused docker compose -f deploy/docker-compose.yml down --volumes --remove-orphans; \
	fi
	rm -f "$(COMPOSE_ENV)"
	$(MAKE) "$(COMPOSE_ENV)"
	cd deploy && DATABASE_URL= $(COMPOSE) up --build --wait
	$(MAKE) bootstrap-admin
	$(MAKE) local

dev:
	uv --directory workbench sync --all-groups --all-extras
	uv --directory backend sync --all-groups --all-extras
	npm --prefix frontend ci

bootstrap-admin:
	cd deploy && $(COMPOSE) exec server .venv/bin/python -m lza_registry.auth $(if $(filter 1,$(DEV_SHORT_PASSWORD)),--allow-short-password)
