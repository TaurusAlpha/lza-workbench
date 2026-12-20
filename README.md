# LZA Workbench

LZA Workbench helps engineers initialize and operate AWS Landing Zone Accelerator (LZA)
workspaces from their own machines. The central registry records customers, installation
generations, published observations, worker access and jobs. Connected init adopts an existing
LZA deployment from each engineer's machine using the management account as the matching key.

- [Repository architecture](docs/FILE-ARCHITECTURE.md) explains how the components fit together.
- [Workbench guide](workbench/README.md) covers installation, `lza` commands, and local development.
- [Registry guide](backend/README.md) covers the server, frontend, and PostgreSQL setup.
- [Manual acceptance checklist](docs/phase-0-acceptance.md) covers onboarding, worker controls and the current frontend shell.

## Development workflow

Run `make` from the repository root for a summary of available targets:

- `make dev` — install development dependencies for `workbench/`, `backend/`, and `frontend/`
- `make bootstrap-admin` — create the initial administrator interactively after startup
- `make up` / `make down` — start or stop the local Registry stack (`down` preserves persistent data)
- `make front` / `make back` — rebuild and restart the Registry server after frontend or backend changes
- `make local` — build and reinstall the local `lza` CLI for the current user
- `make check` — run Ruff, import-linter, TypeScript, and ESLint checks
- `make docs` — regenerate the repository map and architecture index
- `make reset` — destructively recreate the local Registry database volume, regenerate `deploy/.env`, rebuild the stack, and reinstall `lza` (invalidates existing worker credentials and requires re-enrollment)
