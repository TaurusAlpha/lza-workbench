.PHONY: all build workbench-build registry-build up down docs repo-map file-architecture

REPOMIX_VERSION ?= 1.18.0

all: build

build: workbench-build registry-build

workbench-build:
	uv build

registry-build: registry/.env
	cd registry && docker compose build

registry/.env:
	@set -euC; umask 077; \
		password=$$(openssl rand -hex 24); token=$$(openssl rand -hex 24); \
		printf 'POSTGRES_PASSWORD=%s\nREGISTRY_ADMIN_TOKEN=%s\n' "$$password" "$$token" > "$@"

up: build
	cd registry && docker compose up --no-build --wait

down:
	cd registry && docker compose down

# LLM-facing repository map: generated on demand and gitignored to avoid commit churn
repo-map:
	npx --yes repomix@$(REPOMIX_VERSION)

# Human-facing repository map: generated from the filesystem and module purpose docstrings
file-architecture:
	python3 scripts/generate_file_architecture.py

docs: repo-map file-architecture
