# LZA Registry

The registry is a standalone FastAPI service for registering customers and retaining internal
installation generations, snapshots, workers, access controls and publication jobs. Open [http://127.0.0.1:8081](http://127.0.0.1:8081) for
the registry UI.
Sign in with the bootstrapped administrator account. The session survives reload.
Interactive API documentation is available at [http://127.0.0.1:8081/docs](http://127.0.0.1:8081/docs).

## How this relates to the lza tool

Workbench runs AWS operations on the engineer's machine. Customer detail queues **Publish status now**
for a [local HTTPS worker](../workbench/README.md#local-worker). Registry Contract v2 keeps generation
history under each customer. The consolidated `0001_registry` revision creates the fresh schema.

## Start locally

Run from the repository root on a fresh local stack:

```sh
make up
make bootstrap-admin
```

Enter a username and a password of at least 16 characters at the interactive prompts. The
password is entered twice without echo. Bootstrap refuses to replace an existing administrator.
For a local development Registry, run `make bootstrap-admin DEV_SHORT_PASSWORD=1` to allow a
short password. This option also works with `make reset DEV_SHORT_PASSWORD=1`.
Use `make down` to stop the stack, or `make front` / `make back` to rebuild it. Normal startup
applies the Alembic baseline and preserves data and credentials.

The default HTTP listener is loopback only. Use a trusted HTTPS endpoint for remote browser access. Workers accept HTTP for development and HTTPS when available. HTTP exposes worker credentials on the network. Keep the frontend and API on the same origin. The loopback browser must
support Secure cookies on its local development origin.

The private Compose environment file contains the PostgreSQL password. The Phase 0.3 schema is a
fresh baseline without a transition for earlier databases. A database already stamped
`0001_registry` before Phase 0.3 does not gain the authentication tables by restarting or
rebuilding the server. Startup and bootstrap report the missing tables. Use a separate fresh
database if the existing data must be kept. `make reset` explicitly destroys the
local Registry volume after confirmation, regenerates the PostgreSQL password, starts the stack,
prompts for a new administrator and reinstalls the CLI. Old sessions and worker credentials become
invalid. Workers must re-enroll. If you exit at bootstrap, rerun `make bootstrap-admin`.

For a directly started backend, set `DATABASE_URL` to a fresh PostgreSQL database, then run from
`backend/`:

```sh
uv sync --locked
uv run alembic upgrade head
uv run python -m lza_registry.auth
uv run uvicorn lza_registry.main:app --host 127.0.0.1 --port 8081
```

## Authentication

- `POST /api/v1/auth/login` accepts username and password. Password hashes use Argon2id.
- `GET /api/v1/auth/session` reads the eight-hour session.
- `POST /api/v1/auth/logout` revokes the session and clears its Secure, HttpOnly, SameSite=Strict cookie.
- Unsafe administrator requests and login require `X-Registry-CSRF: 1`. Cross-origin browser
  requests are rejected. Eight failed sign-ins in a 15-minute window temporarily block login.
- Worker enrollment and scoped worker bearer credentials are independent of Web sessions.
  Workers have no administrative access.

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

Use **Register manually** on the Customers page to register through this administrative path.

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

The authenticated customer History view displays observed changes. For synthetic demo data,
start a trusted HTTPS loopback endpoint and run from the repository root:

```sh
uv --directory backend run python scripts/demo_changes.py --url https://localhost:8443
```

Enter the administrator credentials when prompted. The script signs in using the same Web session
API and signs out afterward. It creates a random customer ID by default. Use
`--close --customer-id <id>` only to close the synthetic demo generation.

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
create databases. Pytest creates and drops its own temporary database for each test.
