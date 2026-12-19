# LZA Workbench

LZA Workbench helps engineers initialize and operate AWS Landing Zone Accelerator (LZA)
workspaces from their own machines. The central registry records customers, installation
generations, published observations, worker access and jobs. Connected init adopts an existing
LZA deployment from each engineer's machine using the management account as the matching key.

- [Repository architecture](docs/FILE-ARCHITECTURE.md) explains how the components fit together.
- [Workbench guide](workbench/README.md) covers installation, `lza` commands, and local development.
- [Registry guide](backend/README.md) covers the server, frontend, and PostgreSQL setup.

- [Phase 0 acceptance runbook](docs/phase-0-acceptance.md) covers onboarding, worker controls and the current frontend shell.
