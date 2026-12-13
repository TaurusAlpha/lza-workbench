# LZA Registry

The registry is a standalone FastAPI service for registering LZA customers and installations.
Open [http://127.0.0.1:8081](http://127.0.0.1:8081) for the customer installation list.
Paste `REGISTRY_ADMIN_TOKEN` to sign in. Reloading the page clears the token.
Interactive API documentation is available at [http://127.0.0.1:8081/docs](http://127.0.0.1:8081/docs).

## How this relates to the lza tool

The `lza` tool runs AWS operations on the engineer's machine and sends observations to the
registry through `lza registry publish`. The registry stores and displays those snapshots by
customer and installation. See the [component map](../docs/FILE-ARCHITECTURE.md).

## Start locally

From the repository root, run `make up`. The build generates a private `deploy/.env` with
random local credentials if the file is missing. Use `make down` to stop the stack and retain
its data.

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

All `/api/v1` routes require the administrator bearer token. The service refuses to start
if `REGISTRY_ADMIN_TOKEN` is missing or shorter than 24 characters.

To run the API directly with uv, supply `REGISTRY_ADMIN_TOKEN` and a host-reachable
`DATABASE_URL` in the environment, then run from this directory:

```sh
uv sync --locked
uv run alembic upgrade head
uv run uvicorn lza_registry.main:app --host 127.0.0.1 --port 8081
```

## Develop the customer list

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

## Register a customer and installation

From `backend/`, load the deployment environment with `. ../deploy/.env`, then run:

```sh
curl --fail-with-body http://127.0.0.1:8081/api/v1/customers \
  -H "Authorization: Bearer $REGISTRY_ADMIN_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"id":"comm-it-test","display_name":"Comm-IT Test"}'

curl --fail-with-body http://127.0.0.1:8081/api/v1/customers/comm-it-test/installations \
  -H "Authorization: Bearer $REGISTRY_ADMIN_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{
    "id": "one",
    "expected_management_account_id": "123456789012",
    "expected_home_region": "eu-west-1",
    "expected_installer_stack_name": "AWSAccelerator-InstallerStack"
  }'
```

Use the registered IDs in `lza-workspace.yaml`:

```yaml
registry:
  url: http://127.0.0.1:8081
  customer_id: comm-it-test
  installation_id: one
```

Closing an installation preserves its record and original closing time. Register a new ID for
a fresh installation. The per-customer installation list includes both active and closed records.

## Publish and read snapshots

After registering with the curl commands above, set the workspace's `aws.account_id`,
`aws.region`, and installer stack name to the registered values. From that workspace,
pass the registry token to the Workbench agent and publish:

```sh
LZA_REGISTRY_TOKEN="$REGISTRY_ADMIN_TOKEN" lza registry publish
curl --fail-with-body http://127.0.0.1:8081/api/v1/installations/one \
  -H "Authorization: Bearer $REGISTRY_ADMIN_TOKEN"
```

Every accepted publication adds a snapshot. The registry binds the installer stack ID when
it is first observed. Register a new installation under the same customer after a reinstall.

`GET /api/v1/installations` supports `customer_id` and `status` filters. Both the list and detail
return the latest collection outcome for each resource and retain its last observed value and
age when a newer collection fails. Both LZA versions use the installer stack's observation.
An installation is stale before its first publication or when the last receipt reaches
`REGISTRY_SNAPSHOT_STALE_HOURS` (24 by default).

## Observed changes

Use `GET /api/v1/installations/{installation_id}/changes` (`listInstallationChanges` in OpenAPI)
for one installation or `GET /api/v1/changes` (`listChanges`) for the registry-wide feed.
Both accept `limit` and `offset`.
The registry-wide feed also accepts `customer_id`, `installation_id`, `severity`, and
`since` (a timezone-aware timestamp compared with the snapshot receipt time).

```sh
curl --fail-with-body \
  -H 'Authorization: Bearer <administrator-bearer-token>' \
  '<registry-url>/api/v1/installations/<installation-id>/changes?limit=20'
```

Changes are detected only when a snapshot is published, so detection is as fresh as the last
`lza registry publish`.

**Demo data for Observed Changes.** With the local registry running and `REGISTRY_ADMIN_TOKEN`
exported, run `uv --directory backend run python scripts/demo_changes.py` from the repository root.
Pass `--close` to close the demo installation. The history is append-only, so closed demo
installations remain listed as `CLOSED`. Filter **Installation lifecycle** to `ACTIVE` to hide them.

## Run checks

From the repository root, run `make backend-test`. It uses an existing
`REGISTRY_TEST_POSTGRES_URL` or builds the local test database URL from `deploy/.env`.
For manual checks from `backend/`, with the Compose database running and its settings loaded:

```sh
uv run --locked ruff check .
uv run --locked ruff format --check .
REGISTRY_TEST_POSTGRES_URL="postgresql+psycopg://registry:$POSTGRES_PASSWORD@127.0.0.1:${POSTGRES_PORT:-5433}/postgres" \
  uv run --locked pytest
```

The test URL must target the PostgreSQL maintenance database `postgres` with permission to
create databases. Pytest creates and drops its own temporary database for each test session.
