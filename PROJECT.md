# LZA Workbench

## Purpose

LZA Workbench is a local, workspace-based application for AWS Landing Zone Accelerator engineers.

It assists with creating and managing customer-specific LZA workspaces and automates common LZA configuration, deployment, validation, and troubleshooting workflows.

LZA Workbench provides a standalone CLI, a Local GUI and an outbound local worker. The central
Registry frontend is the primary interactive interface for cross-customer visibility and supported
job requests. The Local GUI remains available for existing workspace workflows during migration.
The CLI supports local operations, automation, SSH and recovery independently of the Registry.
AWS operations and AWS credential resolution remain local to Workbench.

The project is initially a personal engineering productivity tool, but its structure should remain suitable for wider use.

## Scope

LZA Workbench is strictly focused on AWS Landing Zone Accelerator workflows.

In scope:

- Customer workspace initialization and import.
- LZA installer lifecycle operations.
- Customer `aws-accelerator-config` management.
- Configuration synchronization.
- LZA pipeline execution and monitoring.
- Workspace and deployment status.
- LZA-specific validation and diagnostics.
- Support for multiple LZA versions and supported repository/source types.
- Future LZA-specific configuration generation and AI-assisted workflows.

Out of scope:

- Generic AWS infrastructure management.
- Generic DevOps automation.
- Autonomous AI modification of customer AWS environments.

## Workspace Model

The application is workspace-based.

Each local workspace is an independent execution context outside this repository. Multiple local
workspaces may refer to the same LZA installation. The central registry owns customer target
metadata and internal installation generations. The accepted registry direction is
customer-centric, with at most one active generation per customer and retained history across
reinstalls.

Example:

```text
customers/
  example/
    lza-workspace.yaml
    aws-accelerator-config/
    aws-accelerator-installer/
    .lza/
      logs/
      state.json
```

### Declarative Configuration

`lza-workspace.yaml` is the declarative source of truth for a local workspace.

It remains a single human-readable document (`WorkspaceConfig`) with separated logical ownership between:

- Customer and AWS environment target metadata (`CustomerConfig`, `LzaConfig`, `CustomerEnvironmentTarget`, and target account/region in `AwsConfig`).
- Installer settings (`LzaInstaller`) and remote configuration source settings (`ConfigurationRepositoryConfig`).
- Feature-local relative workspace paths (`installer.local_path`, `configuration.local_path`).
- Engineer-specific AWS execution preferences (`AwsConfig`: optional profile, role ARN, credential priming).

`CustomerEnvironmentTarget` projects the customer and environment resource targets so observation and pipeline workflows can operate without engineer-specific AWS profiles or local filesystem paths.

### Runtime State

`.lza/state.json` stores local operational information discovered or produced during command execution.
The Registry owns customer targets, installation generations, published observations, worker
enrollment and presence, customer access policy and job records. AWS and the configured repository
or bucket are authoritative for deployed resources and remote configuration. Working copies and
synchronization baselines stay on each engineer's machine.

The local state document's `workspace`, `installer`, `configuration`, `pipelines`, and `uninstall` sections are feature-owned
models that distinguish between:

- Local workspace and template initialization metadata (`WorkspaceMetadataState`, `InstallerTemplateState`, `ConfigurationTemplateState`).
- Local synchronization baselines (`ConfigurationSyncBaseline`, local installer template digest).
- Cached AWS resource observations (`InstallerStackObservation`, `PipelineObservationRecord`).
- Local operation records (`InstallerDeploymentRecord`, `ConfigurationTransferRecord`, `PipelineOperationRecord`, `UninstallState`).

`workspace` validates and atomically persists the enclosing document. Persisted documents must match the current schema.

Runtime state must not duplicate declarative configuration already stored in `lza-workspace.yaml` unless specifically required for operational efficiency and state reconciliation. Engineer caller identity is an execution-time concern (`AwsExecutionContext`) and is not persisted as customer state.

Greenfield development requires no compatibility layer or transitional backfill unless the owner
approves one. Recover local metadata with the explicit import or repair flow. Preserve working
configuration files and obtain owner approval before replacing any existing database.

## Core Architecture

### AWS Client Management

AWS SDK initialization is centralized.
AWS authentication is external to LZA Workbench. Workspaces must not persist AWS credentials or secrets; profiles, assumed roles, environment credentials, and workload identity are supplied by the execution environment.

- `AwsClientFactory` is the single mechanism for creating boto3 sessions and service clients.
- `AwsExecutionContext` represents local AWS execution identity and client construction separately from customer resource target identity.
- Each AWS-backed action resolves or receives a request-scoped `AwsExecutionContext`.
- Interface handlers pass user intent into feature-owned actions rather than constructing AWS clients.
- AWS service modules receive clients rather than creating their own sessions.
- Authentication resolution, retry configuration, and shared AWS client behavior belong in the centralized factory.

### Application Boundaries

- Web and CLI handlers should coordinate feature-owned actions rather than contain substantial business logic.
- Business logic should live in appropriate Python modules outside the CLI layer.
- AWS-specific behavior should remain separated from workspace/configuration logic where practical.
- Customer-owned LZA configuration is independent from installer source-code management.

### Package Responsibilities

The application follows feature-owned actions with explicit interface and infrastructure
boundaries:

- `interfaces.cli` owns command registration, parameters, prompting, confirmation, terminal
  rendering, and translation of application errors into process results.
- `interfaces.web` owns HTTP routing, request/response translation, browser-facing presentation,
  and session concerns. It must not own LZA business policy.
- `interfaces.agent` owns snapshot publication and communication with the central service. It calls
  the same feature-owned observation actions as CLI and Web, publishes an explicit projection, and
  keeps local execution details on the engineer's machine.
- `workspace` is the local workspace document and lifecycle boundary. It owns workspace schema
  composition, local paths, structural readiness assessment, and persistence of `lza-workspace.yaml`
  and `.lza/state.json`. `WorkspaceContext` represents a local workspace on disk rather than a
  universal execution context. File-dependent operations load a `WorkspaceContext` or accept explicit
  filesystem inputs, while AWS-only operations accept `CustomerEnvironmentTarget`, `WorkspaceConfig`,
  or explicit resource identifiers alongside `AwsExecutionContext` without requiring local workspace
  files.
- `configuration`, `installer`, and `pipeline` own their respective schemas, business rules,
  actions, and runtime-state transition rules. They must not delegate their policy to
  `workspace`; `workspace` persists the resulting validated state document when operating against a
  local workspace.
- `status` owns cross-feature observation composition, operational health derivation, and unified
  typed summaries shared by CLI, Web, and agent interfaces. AWS collection outcomes (`OBSERVED`, `ABSENT`,
  `ACCESS_DENIED`, `AUTH_UNAVAILABLE`, `COLLECTION_FAILED`, `NOT_COLLECTED`) and observation timestamps
  are kept separate from operational health and persistence.
- `infrastructure.aws` and `infrastructure.github` contain thin external-service adapters that
  accept resolved inputs, call external APIs, and return structured observations without deriving
  feature policy.
- `resources` contains packaged data only; customer-owned workspaces and configuration remain
  outside the package.

Dependencies point from interfaces to feature packages, from feature packages to infrastructure,
and from every feature to the workspace document boundary when it needs workspace data. Feature
packages may collaborate directly where an action genuinely spans features, but interfaces must
not duplicate that orchestration. Infrastructure adapters must not import workspace or feature
policy. Shared behavior belongs to the feature that owns the rule rather than generic `core`,
`utils`, or `helpers` modules.

The package-level direction is `interfaces -> status/features -> infrastructure`, with
`workspace`, `configuration`, `installer`, and `pipeline` forming the collaborating feature layer.
CLI, Web, worker, and MCP interfaces should reuse the same feature-owned actions rather than
duplicating business logic.

### Error Handling

Application errors must remain independent of presentation and execution interfaces.

- Business logic should raise application-specific exceptions rather than Typer, Rich, HTTP, or other interface-specific errors.
- CLI handlers translate application errors into user-facing output and exit codes.
- Web handlers translate the same errors into HTTP responses and browser-facing messages.
- Headless-service interfaces may translate the same errors into structured results, logs, or worker status.
- Typer/Click usage exceptions should be reserved for invalid command-line arguments or invocation syntax.
- Unexpected programming errors should remain distinguishable from expected application failures.
- Expected user-facing errors should identify the failed operation and provide actionable
  remediation when it is known.

### Workspace Readiness

Local workspace commands operate against explicit local workspace readiness (`WorkspaceCapability` /
`WorkspaceAssessment`) rather than independently repairing missing workspace configuration.

`lza init` and `lza import` establish or complete the local workspace.

`WorkspaceAssessment` evaluates local structural and configuration validity (`METADATA_VALID`,
`CONFIGURATION_PRESENT`, `INSTALLER_CONFIGURED`) from `lza-workspace.yaml` and local filesystem
state without depending on `.lza/state.json`.

AWS authentication validity, remote resource availability, and deployed-resource health are separate
from local workspace readiness and are validated by the feature actions that require them.

## Interface Design Principles

The central frontend is customer-centric. The shipped application shell supports hash-based
customer and Workers links, customer search, sidebar resizing and collapse, and light and dark
themes. Customer tabs and the active-evidence Overview follow in Increment 1.2. Expose meaningful
LZA actions and preserve separate history, resource evidence and job outcomes.

The central interface uses an outbound local worker. Workbench accepts HTTP for development
and HTTPS when available. HTTP sends worker credentials without transport encryption. The server stores
observations and coordinates jobs. AWS authentication, workspace bindings and execution remain on
the engineer's machine. The CLI remains usable when the server is unreachable. Destructive
execution stays in the terminal as capabilities migrate from the Local GUI. The customer-centric
registry queues only `status.publish`. The worker reuses the publisher with a verified explicit
target and leaves local workspace files unchanged.

Administrators enroll and revoke workers and may explicitly allow, block or restore customer access.
Separate worker credentials identify each executor. The Registry derives presence from authenticated
communication. Dispatch requires current customer access, an enabled local binding and a supported
job schema. Worker intake additionally checks lease ownership. Publication is requested in the central Web UI and performed by the worker. Standalone CLI operations remain independent.

Connected `lza init` adopts existing deployments using read-only AWS discovery and the configured
configuration repository. Match customers by unique management account ID and verify region, installer
name and stack ARN. Keep the internal customer ID stable across local aliases and independently
authenticated workspaces. The Registry trusts registered workers' local AWS identity assertions.
Completed onboarding grants worker access unless an administrator has blocked it. One worker binds
one local workspace per customer. Separate engineers use their own workspaces and AWS contexts.

Connected init stages the installer settings, configuration download and sync baseline locally in a
new destination. It performs AWS and repository reads. It finalizes Registry authorization before
installing the staged directory, then saves the local binding. A finalization followed by local failure
can leave a customer/access record without local readiness. Retry to match that record, or complete
the local bind if the workspace was installed. Review a destination left by forced interruption before
retrying. Connected init can bind a successor using the same live installer and closure timing checks as
snapshot intake. Publication jobs are customer-scoped and require their own snapshot receipt
for successful completion.

Workbench is one of several ways to operate LZA. External changes are routine. Show Workbench
job outcomes separately from observed AWS resource and pipeline status. An `interrupted` job
does not establish the outcome of an AWS execution.

The following are requirements for future dispatched mutations. Reviewed plans have no fixed TTL. Immediately before mutation, verify the target identity,
operation-specific revisions and live preconditions. A Git revision alone is insufficient.
Worker leases expire independently and must be valid for worker execution. After failed,
interrupted or partially completed mutations, refresh affected observations. Keep recovery
gates in place until reconciliation establishes that conflicting operations are safe. Phase 3 also
requires a shared cross-process local operation lock and durable recovery marker. The current
read-only worker neither acquires that mutation gate nor provides a reconciliation workflow.

General principles:

- Prefer interface actions that represent meaningful LZA operations.
- Keep Web routes and CLI command handlers thin; neither interface should duplicate orchestration.
- Keep planning/read-only behavior separate from mutation where practical.
- AWS-mutating operations must have clear command intent.
- Destructive operations must require an explicit confirmation or override and should provide a
  non-mutating preview when practical.
- Prefer reconciliation semantics when initial deployment and later updates represent the same operation.
- Avoid duplicate commands that provide overlapping workflow semantics.
- Keep explicit control available for operations such as synchronization, execution, and monitoring.

The current command set, detailed command behavior, unresolved command-design decisions, and implementation status are maintained in `TODO.md`.

## Registry authentication

The Registry has two authentication paths. The Web UI uses the bootstrapped administrator username
and Argon2id password with an eight-hour server-side session and a Secure, HttpOnly, SameSite=Strict
cookie. Browser mutations require a same-origin CSRF header. The Registry also accepts individual
worker credentials for worker operations only. Enrollment and worker configuration stay separate
from Web UI sessions. Normal startup preserves the administrator and databases.

## Development Model

The project evolves rapidly.

Documentation therefore has intentionally separate responsibilities:

- `PROJECT.md` defines durable project identity and architectural invariants.
- `TODO.md` maintains the command inventory, planned feature work, improvements, and unresolved
  decisions. Completed items may remain checked until they are manually verified and removed.
- `ROADMAP.md` records possible product directions that require discussion before becoming
  implementation work in `TODO.md`.
- `AGENTS.md` defines the current implementation and coding baseline for AI-assisted development.
- `README.md` documents current user-facing and development usage.
- `docs/REVIEW.md` is an optional review-specific instruction set used when explicitly requested.

Detailed feature specifications should not be duplicated in `PROJECT.md`.

### Testing and Verification Philosophy

- Real execution through the affected interface and declarative workspace outcomes are the primary sources of truth for behavior.
- Automated tests are supporting regression tools, not feature design drivers.
- Production code must never be compromised or complicated (e.g. via mock hooks, test callbacks, or artificial indirection) solely to satisfy tests.
- Static architectural tests (`workbench/tests/test_package.py`) enforce layer boundaries and import rules without mocking.
- Heavy unit testing of external integrations (AWS, Git subprocesses) is discouraged in favor of focused contract checks and manual/smoke execution through the affected interface.

## Architectural Change Rule

Update this document only when a change affects a durable project-wide assumption or architectural boundary.

Examples include:

- changing ownership of AWS authentication;
- changing the workspace/source-of-truth model;
- changing AWS client construction;
- changing major application-layer responsibilities;
- changing fundamental interface design principles.

Feature behavior, individual commands, implementation details, repository refactors, and temporary design decisions belong elsewhere.

## Technical Direction

The current implementation uses:

- Python
- Typer
- Pydantic
- boto3
- FastAPI
- ruamel.yaml
- Rich
- pytest
- Uvicorn
- uv

These are implementation choices rather than permanent architectural requirements unless explicitly promoted to an architectural constraint.

## Future Direction

Natural areas of future development include:

- LZA configuration validation;
- version-aware schemas;
- pipeline monitoring and diagnostics;
- config diff/reporting;
- configuration generators;
- security and policy pack integration;
- optional LZA-focused MCP/AI assistance;
- authenticated multi-user access to the central registry.

Product directions belong in `ROADMAP.md`; concrete implementation work belongs in `TODO.md`.

AI should assist with analysis, generation, validation, and troubleshooting. It should not become the primary autonomous execution mechanism for customer environments.
