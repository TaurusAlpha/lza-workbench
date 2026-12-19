# LZA Registry

The registry is a standalone FastAPI service for registering customers and retaining internal
installation generations, snapshots, workers, access controls and publication jobs. Open [http://127.0.0.1:8081](http://127.0.0.1:8081) for
the registry UI.
Paste `REGISTRY_ADMIN_TOKEN` to sign in. Reloading the page clears the token.
Interactive API documentation is available at [http://127.0.0.1:8081/docs](http://127.0.0.1:8081/docs).

## How this relates to the lza tool

The `lza` tool runs AWS operations on the engineer's machine and sends observations to the
registry through `lza registry publish`. Registry Contract v2 is customer-centric and tracks
reinstallations as internal generations. The Workbench publisher and frontend use the same
customer-centric contract. Customer detail also queues **Publish status now** for a
[local HTTPS worker](../workbench/README.md#local-worker). The consolidated `0001_registry` revision creates the fresh schema. See the [job API](../docs/job-execution-design.md#11-the-first-slice-framework--statuspublish).
See the [component map](../docs/FILE-ARCHITECTURE.md).

## Start locally

From the repository root, run `make up`. The build generates a private `deploy/.env` with
random local credentials if the file is missing. Use `make down` to stop the stack and retain
its data, `make front` or `make back` to rebuild and restart the `server` container without resetting
data, and `make reset` when you intentionally want to wipe the local database volume and regenerate
`deploy/.env` credentials.

During greenfield development, schema changes stay consolidated in the single `0001_registry`
baseline. Normal startup runs `alembic upgrade head` and never automatically resets the database.
If an existing local database references a removed Alembic revision, startup fails with guidance to
run `make reset` (or inspect/restore the database if data must be kept). Running `make reset`
invalidates existing worker credentials and requires re-enrollment.

For Phase 0.2, use a fresh database. The Alembic revisions define a unique management account and
a durable block per worker and customer. In **Workers**, create registrations and manage access as
needed. Connected init grants customer access automatically after successful local adoption. Place the registry behind a trusted HTTPS endpoint
for worker use. See [local setup and enrollment](../workbench/README.md#local-worker).

To run Compose directly from `deploy/`, copy `.env.example` to `.env` if needed and fill in
`POSTGRES_PASSWORD` and `REGISTRY_ADMIN_TOKEN`. Run `openssl rand -hex 24` separately for each
value. Keep `.env` private and outside version control.

```sh
docker compose up --build --wait
curl --fail http://127.0.0.1:8081/healthz
```

Compose waits for PostgreSQL, then applies the Alembic migrations before starting the API.
PostgreSQL data persists in a named volume. The API and PostgreSQL are published on loopback
ports 8081 and 5433 by default. Set `REGISTRY_PORT` or `POSTGRES_PORT` to change the host ports.
The service uses `DATABASE_URL`, which Compose defaults to its local PostgreSQL instance.
Use a `postgresql+psycopg://` URL and percent-encode reserved characters in the password.

Administrator API routes require the administrator bearer token. Worker routes use a single-use
enrollment token for registration and an individual worker bearer for subsequent calls. The service refuses to start
if `REGISTRY_ADMIN_TOKEN` is missing or shorter than 24 characters.

To run the API directly with uv, supply `REGISTRY_ADMIN_TOKEN` and a host-reachable
`DATABASE_URL` in the environment, then run from this directory:

```sh
uv sync --locked
uv run alembic upgrade head
uv run uvicorn lza_registry.main:app --host 127.0.0.1 --port 8081
```

## Develop the Registry frontend

Start the server, then run from `frontend/` with Node.js 22 and npm:

```sh
npm ci
npm run dev
```

Open the URL printed by Vite. It proxies API and registry guide requests to
`http://127.0.0.1:8081`. Set `REGISTRY_API_URL` before starting Vite to use a different local port.
After changing the API, regenerate the frontend types from the running registry:

```sh
npm run generate:api -- http://127.0.0.1:8081/openapi.json
npm run typecheck
npm run lint
npm test
npm run build
```

Compose builds the Vite bundle into the `lza-server` image. FastAPI serves the page and API on
the same origin. When running FastAPI directly from `backend/`, build the bundle first to serve
the page at `/`.

## Administrative customer registration

Connected init is the standard onboarding flow. The administrative endpoint remains available and
creates a customer and its first unbound active generation in one request. Use the
[acceptance runbook](../docs/phase-0-acceptance.md) for current onboarding and worker checks.

```sh
curl --fail-with-body http://127.0.0.1:8081/api/v1/customers \
  -H 'Authorization: Bearer <administrator-bearer-token>' \
  -H 'Content-Type: application/json' \
  -d '{
    "id": "comm-it-test",
    "display_name": "Comm-IT Test",
    "expected_management_account_id": "123456789012",
    "expected_home_region": "eu-west-1",
    "expected_installer_stack_name": "AWSAccelerator-InstallerStack"
  }'
```

Read the internal generation IDs and customer status with:

```sh
curl --fail-with-body http://127.0.0.1:8081/api/v1/customers/comm-it-test/generations \
  -H 'Authorization: Bearer <administrator-bearer-token>'

curl --fail-with-body http://127.0.0.1:8081/api/v1/customers/comm-it-test/status \
  -H 'Authorization: Bearer <administrator-bearer-token>'
```

Close a specific generation with `POST /api/v1/customers/{customer_id}/generations/{generation_id}/close`
and a required reason. A later eligible live snapshot opens a successor generation as needed.

## Publish and read snapshots

The backend accepts only v2 at `POST /api/v1/customers/{customer_id}/snapshots`.

The payload uses `schema_version: 2`, `customer_id`, and `collection_started_at`; it does not
contain a generation ID. Every accepted publication adds an append-only snapshot. Live stack
evidence binds the current generation, and a new stack opens a successor after the closure
boundary. See the [snapshot contract](../docs/registry-contract.md) for validation and ordering.

Generation details expose per-resource latest outcome, retained values, observation age, and
staleness. A generation is stale before its first publication or when the last receipt reaches
`REGISTRY_SNAPSHOT_STALE_HOURS` (24 by default).

## Observed changes

Use `GET /api/v1/customers/{customer_id}/generations/{generation_id}/changes` for one generation
or `GET /api/v1/changes` for the registry-wide feed. Both accept `limit` and `offset`. The
registry-wide feed also accepts `customer_id`, `generation_id`, `severity`, and `since` (a
timezone-aware timestamp compared with snapshot receipt time).

```sh
curl --fail-with-body \
  -H 'Authorization: Bearer <administrator-bearer-token>' \
  '<registry-url>/api/v1/customers/<customer-id>/generations/<generation-id>/changes?limit=20'
```

Changes are detected only when a snapshot is published, so detection is as fresh as the last
`lza registry publish`.

**Demo data for Observed Changes.** With the local registry running and `REGISTRY_ADMIN_TOKEN`
exported, run `uv --directory backend run python scripts/demo_changes.py` from the repository root.
It creates a random customer ID by default. Supply `--customer-id <id>` to choose one, and use
`--close --customer-id <id>` to close that customer's active generation.

## Run checks

From the repository root, run `make check` for Ruff, import-linter, TypeScript, and ESLint checks.
To run the backend test suite manually from `backend/` with the Compose database running and its settings loaded:

```sh
uv run --locked ruff check .
uv run --locked ruff format --check .
REGISTRY_TEST_POSTGRES_URL="postgresql+psycopg://registry:$POSTGRES_PASSWORD@127.0.0.1:${POSTGRES_PORT:-5433}/postgres" \
  uv run --locked pytest
```

The test URL must target the PostgreSQL maintenance database `postgres` with permission to
create databases. Pytest creates and drops its own temporary database for each test session.
