# LZA Workbench TODO

This file maintains the command inventory, planned features, improvements, unresolved design
decisions, and technical debt. Completed items may remain checked until they are manually verified
and removed. Broader product directions belong in `ROADMAP.md` and must be discussed before they
become implementation work in this file.

## Command Inventory

Keep this as the canonical inventory of implemented and planned command names. Planned commands
are identified explicitly in their reference sections.

### Workspace lifecycle

- `lza init`
- `lza import`
- `lza uninstall`
- `lza ui`

### Installer

- `lza installer init`
- `lza installer plan`
- `lza installer deploy`
- `lza installer status` (alias for `lza status installer`)
- `lza installer import`

### Configuration

- `lza config init`
- `lza config pull`
- `lza config push`
- `lza config deploy`
- `lza config status` (alias for `lza status config`)
- `lza config edit`

### Pipeline and status

- `lza pipeline start`
- `lza pipeline watch`
- `lza status`
- `lza status installer`
- `lza status config`

### Registry

- `lza worker register`, `lza worker bind`, `lza worker run`

## Command Reference and Feature Work

Keep every inventory command in this section with a short description, even when it has no open
tasks. Add command-specific enhancements beneath the relevant command instead of removing an
implemented command's section.

### `lza init`

Create a new customer-specific LZA workspace and its local Workbench metadata.

### `lza import`

Adopt an existing local LZA configuration without modifying customer-owned configuration files.

### `lza ui`

Start the local Web interface for workspace setup, status, configuration synchronization, pipeline
inspection, and supported deployment lifecycle operations.

### Workspace AWS ownership

Workspace owns local lifecycle and persistence. Feature deployment actions own the AWS resources
they explicitly require. `lza installer deploy` owns installer prerequisites; configuration
synchronization never provisions missing remotes.

#### Installer prerequisite ownership

- [ ] If retained, define its contract as preparation of shared workspace operational substrate:
  workspace-owned paths/metadata, the Workbench assets bucket, and cross-feature prerequisite
  coordination. It must not become the owner of installer source policy or configuration
  repository policy.

#### Future installer prerequisite enhancements

Installer prerequisites are reconciled from the current installer configuration in `lza-workspace.yaml`.

The future implementation should preserve the following behavior:

#### Installer source

- [x] `RepositorySource=github`

- [ ] `RepositorySource=codecommit`
  - On init or changed configuration:
    - Create or validate the `lza-installer-source` CodeCommit repository in the management account.
  - On import:
    - Validate that the configured repository exists and is accessible.
    - Do not recreate missing imported resources automatically.

- [ ] `RepositorySource=s3`
  - On init or changed configuration:
    - Create or validate the versioned
      `s3-lza-installer-source-<account-id>-<region>` bucket.
  - On import:
    - Validate that the configured bucket exists and is accessible.
    - Do not recreate missing imported resources automatically.
  - Keep installer source packaging, upload, and S3-specific installer template synthesis under installer deployment.

#### Configuration repository

- [x] `ConfigurationRepositoryLocation=codecommit`

- [ ] `ConfigurationRepositoryLocation=codeconnection`
  - On init, changed configuration, and import:
    - Require `ConfigCodeConnectionArn`.
    - Require the configured repository owner, name, and branch.
    - Validate that the CodeConnections connection exists and is accessible.
    - Validate repository accessibility where possible.
    - Do not create CodeConnections or external repository resources.

- [ ] `ConfigurationRepositoryLocation=s3`
  - Treat as a separate LZA-specific configuration workflow.
  - Do not create the LZA-managed `aws-accelerator-config-<account-id>-<region>` bucket during configuration synchronization.
  - When importing an existing deployment, validate the discovered bucket and access.
  - Revisit exact configuration deployment behavior when S3 configuration deployment support is implemented.

### `lza config init`

Initialize local LZA configuration in the current workspace from a packaged configuration template.

### `lza config edit`

Future command for safely modifying selected parts of the local LZA configuration through structured Workbench workflows.

Do not implement until configuration schemas and generation/mutation behavior are sufficiently defined.

Potential future usage:

```text
lza config edit accounts
lza config edit organization
lza config edit regions
lza config edit network
```

Future design checklist:

- [ ] Decide which LZA configuration domains can be safely mutated by Workbench.
- [ ] Define version-aware configuration models before modifying customer YAML.
- [ ] Preserve unsupported and unknown configuration content.
- [ ] Validate proposed changes before writing files.
- [ ] Show planned changes and require confirmation before mutation.
- [ ] Support `--dry-run`.
- [ ] Keep modification local; do not implicitly push or deploy configuration.
- [ ] Ensure `lza config deploy` remains the explicit synchronization and execution workflow.
- [ ] Reuse configuration-generation functionality where appropriate.

### `lza installer init`

Collect and persist installer CloudFormation parameters and workspace settings.

### `lza installer plan`

Inspect AWS and show the CloudFormation actions required for the initialized installer
configuration without modifying AWS resources.

- [ ] Report validation-only readiness for the selected installer source, including its required
  GitHub secret/repository, CodeCommit repository and branch, or S3 source object. Keep source
  provisioning and synchronization in their dedicated future workflows.
  The plan checks the GitHub secret and the CodeCommit repository and branch. GitHub repository
  access and S3 source-object checks remain open.

### `lza installer deploy`

Deploy or update the LZA installer CloudFormation stack in the management account.

Future design decision:

- [ ] Prepare and synchronize installer source code across Amazon S3, AWS CodeCommit, and the official AWS GitHub repository when the configured LZA version or source settings require it.
- [ ] Follow the AWS source-location requirements for S3 packaging and synthesized installer parameters: <https://docs.aws.amazon.com/solutions/latest/landing-zone-accelerator-on-aws/source-code-location.html>.

### `lza installer import`

Discover a deployed installer stack and reconcile its CloudFormation parameters and template data
with the current workspace.

### `lza uninstall`

Uninstall the LZA solution rather than deleting only the installer stack across managed accounts and regions.

Implementation notes:

- AWS retains some data-bearing resources to avoid accidental data loss, so preservation and cleanup choices must be explicit.
- Reference: <https://docs.aws.amazon.com/solutions/latest/landing-zone-accelerator-on-aws/uninstall-the-solution.html>.

Planned work:

- [x] Enforce expected-account verification in the CLI and Web entry points before uninstall planning
  and execution. A live AWS identity must match the expected management account from the workspace.
- [x] Record structured discovery findings during uninstall planning, surface them in CLI and Local
  GUI previews, block apply while findings exist unless `--allow-incomplete-discovery` or the GUI
  override checkbox is explicitly confirmed, and persist the override in uninstall state.
- [x] Bind uninstall execution to a deterministic SHA-256 plan digest over the reviewed deletion
  set (aborting on drift with added/removed items) and key stack resume by `(account_id, region,
  stack_name)`.
- [x] Accept `--plan-digest <digest>` on `lza uninstall` (including `--dry-run`) to verify a
  locally derived plan against a previously reviewed digest and abort with differences on mismatch.
- [x] In Local GUI configuration apply (`Pull`/`Push`/`Deploy`), send `overwrite_confirmed=true`
  only when the user explicitly checks the overwrite confirmation box.

### `lza config push`

Synchronize the local customer `aws-accelerator-config` to the configured remote configuration source without starting the LZA pipeline.

### `lza config pull`

Synchronize the configured remote customer configuration source into the local
`aws-accelerator-config` directory.

### `lza config deploy`

Push the local configuration, start the configuration pipeline, and optionally watch the pipeline
execution to completion.

### `lza pipeline start`

Start the configured LZA pipeline without synchronizing local configuration first.

### `lza pipeline watch`

Monitor an existing pipeline execution without starting a new execution or synchronizing
configuration.

### `lza status`

Show the read-only overall operational status of the current LZA workspace and deployment.

Provides a consolidated high-level summary of workspace identity, installer CloudFormation stack and CodePipeline status, configuration repository and CodePipeline status, and overall deployment health with graceful offline fallback when AWS access is unavailable. Detailed diagnostics remain in `lza status installer` and `lza status config`.

### `lza status installer` and `lza installer status`

Show detailed installer stack status, deployed configuration drift, and optional explicit state or
configuration synchronization.

### `lza status config` and `lza config status`

Show detailed configuration repository status, remote source existence/accessibility, local Git working-tree status and remote revision comparison, configuration pipeline status, and operational metadata.

## Web Interface

The central Registry frontend is the cross-customer interface. Maintain the existing Local GUI
during migration. Central installer deployment belongs to the gated worker design in Phase 4.

Future work:

- [ ] Define a non-duplicative Environment Context view or section for AWS Organization and
  Control Tower context. Decide what information is useful and where it belongs relative to the
  Overview before implementation.

## Central Customer Registry

Implemented registry work:

- [x] Define the versioned publication snapshot schema in `lza_workbench.status.publication`.
  Keep the schema independent of interface, AWS, and workspace runtime types so the agent and
  `backend/` can use it for validation. Define an allowlisted projection of
  `CustomerEnvironmentTarget` and typed status summaries with customer ID, collection start,
  management account, home region, installer stack name, ID, and status, separate configured and
  deployed LZA versions, normalized repository metadata, pipeline results, and resource outcomes
  and timestamps. Exclude installation IDs, AWS profiles, local paths, caller identity, embedded
  credentials, and raw errors.
- [x] Normalize configuration repository metadata for publication. Strip embedded credentials
  from remote locators and omit local paths.
- [x] Link a workspace to the registry using only the registry URL and `customer_id`. Keep tokens
  and secrets out of `lza-workspace.yaml`.
- [x] Verify the local AWS account and region before collection, capture
  `collection_started_at` before the first resource read, and collect without workspace state
  writes.
- [x] Publish v2 snapshots to
  `POST /api/v1/worker/jobs/{job_id}/snapshot` over outbound HTTPS under an authenticated worker lease. Surface target, clock, and generation conflicts with actionable guidance.
- [x] Scaffold the FastAPI service in `backend/` and run it locally with PostgreSQL using Docker
  Compose. Store customers, generations, and snapshots.
- [x] Add append-only snapshot storage to the registry.
- [x] Accept snapshots and expose the latest observed values through customer and generation reads.
  On a denied or failed refresh, retain each resource's last observed
  value, report its age and latest outcome, and mark it stale.
- [x] Let the administrator register customers and open an initial generation before its first
  snapshot is published.
- [x] Build a customer-centric frontend with generated backend API types, customer registration,
  active generation status, generation closure, snapshot history, and generation-scoped Observed
  Changes.

### Registry Contract v2

- [x] Implement the customer-centric backend, Workbench publisher, workspace link, generated
  frontend API types, and customer/generation consumers in
  [Registry Contract v2](docs/registry-contract.md).
- [x] Verify PostgreSQL-backed migration, lifecycle, intake, and concurrency behavior using an
  isolated test database. The clean initial migration and complete backend suite passed against a
  disposable PostgreSQL instance.

### Read-only worker

- [x] Implement `lza worker bind`, outbound `lza worker run`, persistent customer jobs,
  lease handling and the customer detail action for `status.publish`.
- [x] Verify the queue against disposable PostgreSQL and exercise worker publication with
  simulated AWS reads, including rejected targets and unchanged workspace state and template.
- [x] Complete [manual worker acceptance](docs/job-execution-design.md#11-the-first-slice-framework--statuspublish)
  against an HTTPS registry and an externally authenticated test workspace.

### Worker registration and management (Phase 0.1)

- [x] Add enrollment, scoped credentials, revocation, presence, customer assignment, and the
  Workers UI ahead of Phase 1 pipeline inspection.
- [ ] Manually verify Phase 0.1 over HTTPS with a test workspace, including idle presence, offline
  access controls, successful publication, revocation and re-enrollment. Use the
  [current acceptance runbook](docs/phase-0-acceptance.md).

### AWS-native customer onboarding (Phase 0.2)

- [x] Adopt existing deployments with connected init, match customers by management account,
  download configuration read-only and authorize the worker automatically.
- [ ] Verify Phase 0.2 over HTTPS using two independent engineer workspaces and AWS profiles.
  Verify publication, access blocking and the deployed repository types used in practice. See the
  [acceptance runbook](docs/phase-0-acceptance.md).

### Architecture checkpoint and separate greenfield cleanup

- [x] Implement approved successor onboarding, job receipts, administrative access policy and
  focused greenfield cleanup. The disposable PostgreSQL, focused Workbench and frontend suites
  passed. See the [Phase 0.2 checkpoint](docs/phase-0.2-checkpoint.md).

### Web authentication (Phase 0.3)

- [x] Bootstrap a single administrator with an Argon2id password and use server-side Web sessions.
- [x] Remove shared administrator credentials and the direct Workbench Registry publication command.
- [ ] Verify bootstrap, reload, expiration, logout, worker enrollment and job execution over HTTPS.

Future work:

- [ ] Multi-user management.
- [ ] Admin and Engineer roles.
- [ ] Invitation-based registration.
- [ ] Password management and recovery through Web UI.
- [ ] Worker ownership.
- [ ] Personal API keys.
- [ ] SSO.

### Planned worker operations

- [ ] Display Workbench job outcomes separately from observed AWS resource and pipeline status.
  Never show `interrupted` as a pipeline status.
- [ ] Bind plans to reviewed targets and operation-specific revisions without a fixed TTL.
  Recheck identity, revisions, digest and live preconditions immediately before mutation,
  independently of worker lease expiry. Cover external changes with unchanged Git revisions.
- [ ] Refresh affected observations after failed, interrupted or partially completed mutations.
  Preserve recovery gates until [reconciliation](docs/job-execution-design.md#4-mutation-concurrency-and-recovery)
  establishes that conflicting operations are safe.

## Observed Changes

Planned work:

- [x] Define an observed change as a difference between comparable values from successive accepted
  snapshots of the same generation, ordered per resource by observation time. A value is comparable when its
  resource outcome is `OBSERVED` or `ABSENT`. Use the first comparable value as the baseline. Skip
  `ACCESS_DENIED`, `AUTH_UNAVAILABLE`, `COLLECTION_FAILED` and `NOT_COLLECTED`: these are losses of
  visibility already shown as staleness. Compare the next comparable value with the last
  comparable baseline, so a visibility gap never produces a change by itself.
- [x] Compare only settled states for the installer stack status and the pipeline status. Ignore
  intermediate states (`*_IN_PROGRESS` stack statuses, and pipeline `InProgress` and `Stopping`)
  so a single deployment does not produce several entries.
- [x] Derive changes at read time from the append-only snapshots, using the same per-resource
  rules as the current view. Do not keep a second history.
- [x] Add `GET /api/v1/customers/{customer_id}/generations/{generation_id}/changes` and
  `GET /api/v1/changes`. Return paginated results, newest first, with optional customer and
  generation filters on the registry-wide endpoint. Expose full generation history retained in
  snapshots. Include generation ID, field, category, severity, previous and current values, snapshot references, observation
  time when available, and `actor: "unknown"`. Order the feed by the newer snapshot's receipt time.
- [x] Ship a recent-changes indicator and read-only change list in the customer-centric frontend,
  with history scoped to the selected generation.
- [x] Document the known limitation: changes are detected only when a snapshot is published, so
  detection is as fresh as the last accepted CLI or worker publication. Scheduled publication is a separate,
  later decision.

Change rules:

| Published field or resource | Reported change | Category | Severity |
|---|---|---|---|
| `schema_version`, `customer_id`, `management_account_id`, `home_region` | None. Schema version is fixed to v2. Identity and scope are enforced at intake. | — | Excluded |
| `configured_lza_version`, `deployed_lza_version` | Report each version independently when its comparable value changes. Use the installer stack outcome for both, as the current view does. Treat `release/` as a branch prefix. | Version change | Informational |
| Installer stack `name`, `stack_id` | None. Intake checks target identity and rejects a different stack ID with `409` once one is recorded. `ABSENT` does not change binding. | — | Excluded |
| Installer stack `status` | Report a transition between settled statuses. | Stack status change | Informational. Warning when the new status indicates failure or rollback. |
| Any resource (installer stack, configuration repository, either pipeline) | Report a transition from `OBSERVED` to `ABSENT`, and from `ABSENT` back to `OBSERVED`. | Resource absent / reappeared | Warning when absent. Informational when it reappears. |
| Configuration repository `type`, `location` | Report a change of type or normalized location. Combine both into one entry when they change in the same snapshot. | Repository change | Informational |
| Installer and configuration pipeline `name` | Report a name change. Start a new result baseline for that pipeline name. | Pipeline identity change | Informational |
| Installer and configuration pipeline `status`, `execution_id` | Report when the settled result changes, including entry into `Failed` and recovery. Include execution IDs as context. A new execution with the same result adds no entry. | Pipeline result change | Warning on entry into `Failed`. Informational otherwise. |
| Each resource's `observation.outcome`, `observed_at`, `last_attempt_at` | No standalone changes. The outcome determines comparability. `observed_at` supplies the observation time. | — | Excluded |

Notes:

- A null field leaves its last comparable baseline in place. A change is reported at the time the
  difference was seen; the exact time and cause of the underlying change remain unknown, and the
  actor is always unknown in this increment.
- Later, reported local operation outcomes (CLI, Web, or worker) can be related to an observed
  change when both refer to the same installation and there is supporting evidence, such as a
  matching pipeline execution ID. The operation report explains what Workbench attempted; the
  observed change remains a separate fact about what AWS reported. A nearby operation alone does
  not establish who caused a change.

## Frontend Redesign

Design reference: [Frontend Design](docs/frontend-design.md).

### Increment 1.1 — Application Shell

- [x] Review the existing frontend architecture, routing, state management, and API integrations.
- [x] Implement the split-pane shell with Customers and Workers navigation, theme switching, and a searchable, resizable, collapsible customer sidebar.
- [x] Implement hash-based customer and Workers selection, including direct links, navigation after sign-in and registration, and invalid destinations.
- [x] Wire the existing customer detail and Workers screens into the shell with authentication, registration, snapshot history, and publication. Keep generation identifiers and lifecycle controls out of the customer card.
- [ ] Complete manual browser acceptance in light and dark themes, including navigation, session handling, sidebar behavior, and existing workflows.

### Increment 1.2 — Customer Overview

Approved filters are All, Failed, Stale, Unknown and No active installation. Filters may overlap.
Unknown or unfetched evidence implies neither healthy nor failed.

- [ ] Implement URL-based customer tab selection.
- [ ] Implement consistent resource status, observation freshness, and collection outcome presentation.
- [ ] Implement the customer Overview using existing Registry Contract v2 APIs.
- [ ] Integrate the existing `status.publish` workflow and job polling into Overview.

### Subsequent increments

- [ ] Integrate Jobs and History into the customer workspace.
- [ ] Implement Pipelines with latest-execution-first diagnostics.
- [ ] Implement Configuration with revision comparison, diffs, validation, and synchronization.
- [ ] Implement reviewed deployment plans and execution.
- [ ] Implement Installer management.

Design each subsequent increment before implementation. Follow the existing backend and worker capability boundaries. Do not introduce speculative frontend functionality.

## Workspace Configuration

Planned work:

- [ ] Generate JSON Schema directly from `WorkspaceConfig` for YAML editor autocomplete and
  validation. Keep the schema generated and reproducible; do not maintain a separate handwritten
  schema.

## Authentication

Future work:

- [ ] Add read-only discovery and selection of existing local AWS profiles in Web workspace setup.
  Never modify the user's AWS config or credentials files. Use the selected workspace profile as
  the source identity for runtime AssumeRole access to member accounts instead of creating
  per-account profiles.

## LZA Versions

Future work:

- [ ] Add on-demand discovery of official LZA releases in the Web interface. Keep CLI version input
  manual.
- [ ] When changing the configured LZA version, warn the user about relevant breaking or
  configuration changes from the official release notes and require confirmation before
  proceeding. Do not modify customer configuration automatically.
