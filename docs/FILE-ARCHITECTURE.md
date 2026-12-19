# File Architecture

This is a short human-facing map of where project files belong and what they own. The application
tree is generated from the filesystem and the first line of each module purpose docstring by
running `make file-architecture`.

## Components and where they run

```text
Engineer machine                                      Central deployment
  Workbench (CLI + Local GUI + worker)                 Browser runs the Frontend
    ├── Local workspace and AWS                          │ loads page and reads registry API
    └── Agent channel ─── POST snapshot ─────────────► server container (FastAPI + static bundle)
                                                         └── db container (PostgreSQL)
```

| | Workbench | Central server |
| --- | --- | --- |
| Purpose | Set up and operate the active LZA workspace. Publish observations on demand. | Register customers, retain generations and observations, manage worker access and dispatch jobs. |
| Backend | Local FastAPI in `workbench/src/lza_workbench/interfaces/web/` | Registry FastAPI in `backend/` |
| Frontend | Bundled HTML, CSS, and JavaScript for the Local GUI | React, TypeScript, and Mantine in `frontend/`. The server serves the bundle and the browser runs it. |
| AWS access | Uses the engineer's local AWS credentials for operations and observations. | Reads published observations from PostgreSQL. |
| Auth | Local GUI has no application sign-in. Direct publication uses the administrator bearer. Workers use individual credentials. | Administrator routes and scoped worker routes have separate authentication. |
| Data store | `lza-workspace.yaml`, `.lza/state.json`, and local workspace files | PostgreSQL in the separate `db` container, backed by a named volume |
| Default host port | Local GUI at `127.0.0.1:8000` | Server at `127.0.0.1:8081`, PostgreSQL at `127.0.0.1:5433` |
| Start | Run `lza ui` for the Local GUI or invoke a CLI command. | Run `make server-up` at the repository root. |

## Glossary

- **Workbench** is the executor on the engineer's machine, the agent in the architecture.
- **Agent channel** is Workbench's outbound snapshot publication path in `interfaces/agent`. It
  runs inside `lza registry publish` and `lza worker run`.
- **Local GUI** is the page inside Workbench; the retained interface for local operations. Keep it working and
  fix defects; do not start new Web-only features without discussion, because the "Unified Web
  Interface and Local Job Execution" direction in ROADMAP.md may replace it.
- **Server** is the Compose `server` container that runs the Backend and serves the built Frontend.
- **Backend** is the central FastAPI application that implements the registry API.
- **Frontend** is the central browser application for viewing customers, active generation status,
  snapshots, and Observed Changes. Its customer list shows a seven-day change count; a `+` marks a
  lower bound. Customer detail requests publication and retains generation-scoped history.
- **Registry** is the Backend's current function of managing customers, generations, snapshots, workers, access and jobs.
- **Workspace** is a local directory with configuration and state used to operate an LZA deployment.
- **Customer** is the registry record that owns target expectations and groups generations.
- **Generation** is the internal record for one LZA deployment under a customer. A customer has at
  most one active generation and retains prior generations for history.
- **Snapshot** is one versioned publication of observed customer deployment status, stored with
  its generation and receipt time.
- **Worker** polls the registry for `status.publish` jobs using explicit local customer bindings.

## Repository Overview

```text
AGENTS.md                 # Rules for agents working in this repository
README.md                 # Repository overview and links to the Workbench and registry guides
PROJECT.md                # Product scope, architecture, and durable project decisions
TODO.md                   # Command inventory and accepted technical implementation work
ROADMAP.md                # Product directions that require discussion before implementation
Makefile                  # Build, local deployment, and documentation entry points
docs/                     # Human-facing architecture and manual review guidance
backend/                  # Registry API, migrations, and backend tests
frontend/                 # Registry frontend source and tests
deploy/                   # Dockerfile, PostgreSQL and server Compose configuration, and environment example
scripts/                  # Repository maintenance and documentation generators
workbench/                # Workbench Python project, packaged resources, and tests
```

## Application Source

Package and module descriptions below come from their purpose docstrings. `__init__.py` files and
individual static or packaged resource files are omitted to keep the map compact. The tree covers
the Python application packages. See [Frontend source](../frontend/src/) for the browser
application and [Alembic revisions](../backend/migrations/versions/) for the database migrations.

<!-- BEGIN GENERATED APPLICATION TREE -->
```text
workbench/src/lza_workbench/                                  # LZA Workbench package metadata.
├── configuration/                                            # Configuration feature package.
│   ├── inspection/                                           # Remote repository and pipeline inspection for LZA configuration.
│   │   ├── models.py                                         # Structured observation and status models for LZA configuration.
│   │   ├── pipeline.py                                       # Remote configuration CodePipeline inspection and failure diagnostics.
│   │   └── repository.py                                     # Remote configuration repository inspection (S3, CodeCommit, CodeConnections, Git).
│   ├── templates/                                            # Configuration template discovery, resolution, and rendering.
│   │   ├── discovery.py                                      # Resolve and validate LZA configuration templates.
│   │   └── rendering.py                                      # Resolve and render dynamic placeholders in LZA configuration templates.
│   ├── archive.py                                            # Zip archive operations for LZA configuration workspaces.
│   ├── deploy.py                                             # Workflow for deploying LZA configuration (push -> start pipeline -> watch).
│   ├── git.py                                                # Git integration utilities for LZA configuration repositories.
│   ├── initialize.py                                         # Workflow for initializing local LZA configuration from a template.
│   ├── pull.py                                               # Workflow for synchronizing remote LZA configuration to local workspace.
│   ├── push.py                                               # Workflow for synchronizing local LZA configuration to remote repositories.
│   ├── repository.py                                         # Resolved destinations and fixed conventions for LZA configuration repositories.
│   ├── schema.py                                             # Configuration repository and packaging schema models.
│   ├── state.py                                              # Configuration operational state models, synchronization baselines, and transfer records.
│   ├── status.py                                             # Configuration status interpretation, inspection, and reporting workflow.
│   ├── sync.py                                               # Configuration remote synchronization status evaluation and models.
│   ├── validation.py                                         # Validation utilities for LZA configuration files and schemas.
│   └── warnings.py                                           # Configuration warning compilers and diagnostic checks.
├── infrastructure/                                           # External infrastructure adapters and client session management.
│   ├── aws/                                                  # AWS infrastructure adapter package.
│   │   ├── cloudformation.py                                 # AWS CloudFormation service adapter for stack operations.
│   │   ├── codebuild.py                                      # AWS CodeBuild and CloudWatch Logs service adapter.
│   │   ├── codecommit.py                                     # Thin AWS CodeCommit service adapter.
│   │   ├── codeconnections.py                                # AWS CodeConnections integration utilities.
│   │   ├── codepipeline.py                                   # AWS CodePipeline integration utilities.
│   │   ├── dynamodb.py                                       # Thin AWS DynamoDB service adapter.
│   │   ├── ecr.py                                            # Thin AWS ECR service adapter.
│   │   ├── errors.py                                         # AWS error taxonomy and classification for adapters and workflows.
│   │   ├── iam.py                                            # Thin AWS IAM service adapter.
│   │   ├── kms.py                                            # Thin AWS KMS service adapter.
│   │   ├── logs.py                                           # Thin AWS CloudWatch Logs service adapter.
│   │   ├── organizations.py                                  # AWS Organizations service adapter for account discovery.
│   │   ├── s3.py                                             # AWS S3 service adapter for generic object and bucket operations.
│   │   ├── secrets_manager.py                                # Thin AWS Secrets Manager service adapter.
│   │   ├── session.py                                        # Centralized AWS session and execution context for LZA Workbench.
│   │   └── ssm.py                                            # Thin AWS Systems Manager Parameter Store adapter.
│   └── github.py                                             # External GitHub API validation and reachability checks.
├── installer/                                                # Installer feature package.
│   ├── source/                                               # Installer source preparation, repository inspection, and planning.
│   │   ├── inspection.py                                     # Installer source repository inspection and access verification.
│   │   └── planning.py                                       # Installer source precondition planning and CodeCommit plan results.
│   ├── templates/                                            # CloudFormation template handling and inspection for the LZA installer.
│   │   ├── digest.py                                         # Installer CloudFormation template digest and change detection.
│   │   └── retrieval.py                                      # Download, resolve, configure, and validate LZA installer CloudFormation templates.
│   ├── validation/                                           # Installer validation, preflight, and plan safety checks.
│   │   ├── config.py                                         # Installer configuration completeness validation.
│   │   └── preflight.py                                      # Installer deployment preflight and CloudFormation plan safety checks.
│   ├── versions/                                             # LZA release version normalization and deployed installer stack version detection.
│   │   ├── constants.py                                      # Normalize LZA release versions and installer repository branches.
│   │   └── detection.py                                      # Resolve the LZA version of a deployed installer stack.
│   ├── deploy.py                                             # Workflow and operations for deploying the LZA installer CloudFormation stack.
│   ├── drift.py                                              # Installer configuration drift and state alignment calculations.
│   ├── import_deployed.py                                    # Workflow for discovering and importing live AWS installer deployment parameters.
│   ├── initialize.py                                         # Interface-neutral installer settings preparation and application workflows.
│   ├── parameters.py                                         # CloudFormation parameter mapping, formatting, and template alignment for the LZA installer.
│   ├── plan.py                                               # Workflow and result models for planning LZA installer CloudFormation deployment.
│   ├── reset.py                                              # Reset installer settings to current deployed configuration.
│   ├── schema.py                                             # Installer schema and configuration models.
│   ├── state.py                                              # Installer operational state models, stack observations, and deployment records.
│   ├── status.py                                             # Installer stack status query, calculations, and reporting.
│   └── sync.py                                               # Synchronization helpers for reconciling workspace metadata with live AWS installer resources.
├── interfaces/                                               # User and machine interfaces for LZA Workbench.
│   ├── agent/                                                # Local agent interface for publishing Workbench observations.
│   │   └── publication.py                                    # Collect and publish a registry snapshot from a verified local AWS context.
│   ├── cli/                                                  # LZA Workbench Command Line Interface.
│   │   ├── __main__.py                                       # Module entry point for lza_workbench.interfaces.cli.
│   │   ├── configuration.py                                  # CLI commands and presentation for configuration lifecycle.
│   │   ├── input.py                                          # Interactive terminal prompt, choice selection, and input validation helpers.
│   │   ├── installer.py                                      # CLI commands and presentation for installer lifecycle.
│   │   ├── main.py                                           # LZA Workbench command-line interface.
│   │   ├── output.py                                         # Terminal rendering, formatted key-value presentation, and timestamp helpers.
│   │   ├── params.py                                         # Typer parameter declarations.
│   │   ├── pipeline.py                                       # CLI commands and presentation for pipeline execution and monitoring.
│   │   ├── status.py                                         # CLI commands and presentation for workspace status views.
│   │   ├── uninstall.py                                      # CLI command handler and rendering for lza uninstall.
│   │   └── workspace.py                                      # CLI commands and presentation for workspace lifecycle.
│   ├── web/                                                  # Web interface for LZA Workbench workflows.
│   │   ├── static/                                           # Browser HTML, CSS, and JavaScript assets.
│   │   ├── app.py                                            # FastAPI application factory for the local Workbench interface.
│   │   ├── context.py                                        # Active workspace state for the local Web interface.
│   │   ├── dev.py                                            # Development mode endpoints and live-reload event streaming.
│   │   ├── main.py                                           # Local Uvicorn server entrypoint for the Web interface.
│   │   ├── serializers.py                                    # Response serialization helpers for the Web interface.
│   │   ├── status.py                                         # Status API adapter for the Web interface.
│   │   └── uninstall.py                                      # Web API router for LZA uninstallation operations.
│   └── worker/                                               # Outbound read-only registry worker.
│       ├── config.py                                         # Restricted local customer bindings for one HTTPS registry.
│       ├── onboarding.py                                     # Connect a new workspace to an existing LZA deployment via read-only discovery.
│       └── runner.py                                         # Poll for typed publication jobs and renew leases during read-only collection.
├── pipeline/                                                 # Pipeline feature package.
│   ├── failures.py                                           # Pipeline failure interpretation shared by monitoring and status workflows.
│   ├── model.py                                              # Pipeline domain models.
│   ├── observation.py                                        # Single-pass pipeline execution observation.
│   ├── resolution.py                                         # Resolve configured LZA pipeline identities.
│   ├── start.py                                              # Workflow for starting AWS CodePipeline executions.
│   ├── state.py                                              # Pipeline operational state models, execution observations, and operation records.
│   ├── status.py                                             # Workflow for single-pass pipeline execution snapshots and diagnostics.
│   └── watcher.py                                            # Workflow for monitoring AWS CodePipeline executions.
├── resources/                                                # Bundled non-code assets used by LZA Workbench.
│   ├── configuration_templates/                              # Packaged configuration templates.
│   │   └── default/                                          # The default starter LZA customer configuration.
│   ├── installer_templates/                                  # Packaged installer templates.
│   │   └── v1.16.0/                                          # Packaged installer template v1.16.0.
│   └── workspace_examples/                                   # Reference workspace YAML configurations for development and documentation.
├── status/                                                   # Status and operational observation package.
│   ├── health.py                                             # Operational health calculation and aggregation for root and detailed status.
│   ├── observer.py                                           # Workflow for gathering root workspace status data.
│   ├── publication.py                                        # Project Workbench status into a versioned snapshot for registry publication.
│   └── summary.py                                            # Summary presentation models for root status reporting.
├── workspace/                                                # Stable public API for loading and persisting LZA workspaces.
│   ├── layout/                                               # Workspace filesystem layout and scaffolding.
│   │   └── scaffolding.py                                    # Filesystem layout, directory scaffolding, and managed paths.
│   ├── uninstall/                                            # Workspace uninstallation feature package.
│   │   ├── executor.py                                       # Execution engine for LZA solution uninstallation.
│   │   ├── inventory.py                                      # Inventory discovery engine for LZA solution uninstallation.
│   │   ├── models.py                                         # Data models for LZA solution uninstallation.
│   │   ├── retained.py                                       # Retained resource state management and selective deletion.
│   │   └── state.py                                          # Operational state schema for LZA uninstallation.
│   ├── validation/                                           # Workspace capability evaluation and readiness validation.
│   │   ├── capabilities.py                                   # Workspace capability enumeration and evaluation.
│   │   └── readiness.py                                      # Workspace readiness enforcement and directory structure validation.
│   ├── context.py                                            # Local workspace boundary and context resolution.
│   ├── import_workspace.py                                   # Workflow for importing and adopting an existing LZA workspace.
│   ├── initialize.py                                         # Workspace initialization workflow ('lza init').
│   ├── paths.py                                              # Pure workspace naming and path-discovery helpers.
│   ├── persistence.py                                        # Workspace persistence: YAML configuration and atomic JSON state loading/saving.
│   ├── registry_credentials.py                               # Load the local registry administrator credential outside workspace storage.
│   ├── schema.py                                             # Top-level workspace schema models for LZA Workbench.
│   └── target_verification.py                                # Verify an AWS execution context against the configured customer target.
└── errors.py                                                 # Common exception types for LZA Workbench.

backend/src/lza_registry/                                     # Central service for registering LZA customers and installations.
├── api.py                                                    # Administrator endpoints for registry lifecycle, jobs, snapshots, status, and change feeds.
├── auth.py                                                   # Administrator bearer-token configuration and authentication.
├── changes.py                                                # Derive and page generation-scoped observed changes from snapshot history.
├── db.py                                                     # PostgreSQL connection and request-scoped sessions.
├── intake.py                                                 # Validate and append customer-centric v2 snapshots.
├── jobs.py                                                   # Customer publication queue and worker lease protocol.
├── lifecycle.py                                              # Persist and query registry customer and generation lifecycle records.
├── main.py                                                   # FastAPI startup, validation errors, liveness, and web serving for the registry.
├── models.py                                                 # Customer, generation, job, and snapshot records persisted in PostgreSQL.
├── onboarding.py                                             # Match AWS deployment assertions and grant registered workers customer access.
├── schemas.py                                                # Typed API contracts for registry registration, lookup, and health.
├── snapshot_schema.py                                        # Versioned wire contract for snapshots published to the registry.
├── snapshot_view.py                                          # Project generation status from timestamp-ordered v2 snapshot history.
└── workers.py                                                # Administrator worker management and scoped worker authentication.
```
<!-- END GENERATED APPLICATION TREE -->

## Core Persisted Models

Desired configuration and runtime state are stored separately:

```text
WorkspaceConfig (lza-workspace.yaml)
├── schema_version
├── customer
├── aws
├── assets_bucket
├── lza
├── installer
├── configuration
├── pipelines
└── cli_defaults

WorkspaceState (.lza/state.json)
├── schema_version
├── workspace                 # WorkspaceMetadataState (initialized/imported/updated timestamps)
├── installer                 # InstallerState (template, observation, last_deployment)
├── configuration             # ConfigurationState (template, sync, last_push, last_pull)
├── pipelines                 # PipelinesState
│   ├── installer             # PipelineTrackState (observation, last_operation)
│   └── configuration         # PipelineTrackState (observation, last_operation)
└── uninstall                 # UninstallState (status, uninstalled_at, retained_resources)
```

## Unified Status Snapshot

The CLI, Local GUI, and Agent channel consume the same observed workspace status.

```text
Workspace context or explicit environment target + AWS context
              │
              ▼
       WorkspaceObserver (status/observer.py)
              │
              ▼
       RootStatusResult (status/summary.py)
       ├── workspace assessment and AWS identity
       ├── installer stack and pipeline
       ├── configuration repository and pipeline
       └── overall health
              │
              ├── CLI renderer (interfaces/cli/status.py)
              ├── Local GUI response (interfaces/web/status.py)
              └── Agent channel (interfaces/agent/publication.py)
                    └── Publication projection → Registry snapshot endpoint
```

Workbench owns the publication schema and the Backend owns its intake schema. Keeping both
copies lets each application validate the wire format independently. At runtime they exchange
JSON through the snapshot endpoint. The contract test is the only code that imports both models.
See the [Registry snapshot contract](registry-contract.md).
