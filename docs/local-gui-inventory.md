# Local GUI migration inventory

> This inventory records the existing Local GUI and its migration risks. The central frontend now
> provides customer navigation, worker management and status publication. Connected init is a local
> CLI workflow. Follow the [current phase order](job-execution-design.md#phase-gates).

The central registry provides customer identity, internal generation lifecycle, snapshot intake,
generation status, and observed changes. Its snapshots contain installer stack identity/status,
configured and deployed versions, repository type/location, and both pipelines’ latest execution
IDs/statuses, with collection outcome and freshness. Local readiness, detailed diagnostics, and job
execution are new. **AWS** below means the engineer’s local execution context, typically a profile
and optional assumed role. **Local job** means a planned worker job with a pre-bound local
workspace. The current GUI uses `lza-workspace.yaml` for declarative settings and `.lza/state.json`
for observations and operation records. [Registry API](../backend/src/lza_registry/api.py) ·
[Snapshot model](../backend/src/lza_registry/snapshot_schema.py) ·
[Roadmap](../ROADMAP.md#unified-web-interface-and-local-job-execution)

## Screens and panels

### Shell, workspace switcher, and AWS offline panel

The shell shows the selected customer and directory, browser recents, navigation, refresh and theme, and an AWS live/offline pill. `GET /api/workspace/active` calls `load_workspace_context` for customer, path, version and `WorkspaceAssessment` flags. Opening a recent workspace calls `POST /api/workspace/open` → `load_workspace_context` and changes the process-wide selection, clearing its cache and prepared import. Both need local metadata and no AWS. The active check catches all exceptions and shows a failed load as no active workspace. Global Refresh reloads the current view, bypassing relevant status caches.

The AWS pill uses the last supplied status response. The offline panel toggles details, remembers dismissal in browser storage, and can copy a suggested SSO command. SSO happens outside the GUI. Configuration and Pipeline supply only liveness/error to the pill, so profile/region/account context can drop out. Theme, clipboard, and panel controls are browser actions. Central customer and generation navigation belongs in the registry frontend. Opening a disk path belongs in local setup because the path is meaningful only on the engineer’s machine. [Shell](../workbench/src/lza_workbench/interfaces/web/static/js/app.js) · [Routes](../workbench/src/lza_workbench/interfaces/web/status.py)

### Welcome and Recent Workspaces

`#/welcome` shows the active customer/path, typed-path Open, Create/Import links, a static workflow guide, and browser history with name, path, version, and last opened. Read and Open use the routes above. Remove drops one entry immediately, and Clear History confirms before changing browser storage. Opening an invalid recent entry reports the error and leaves the entry in history. The central installation list can replace path-based browsing and use installation IDs for recents. No server job is needed. [Welcome](../workbench/src/lza_workbench/interfaces/web/static/js/welcome.js) · [Recents](../workbench/src/lza_workbench/interfaces/web/static/js/recents.js)

### Setup · Create New Workspace

`#/setup` takes customer, directory (or an automatically derived path), profile, region, version, and Force. `POST /api/workspace/init/preview` → `init_workspace(dry_run=True)` validates the local target and returns `WorkspaceInitResult` for the resolved directory, slug, existing-directory flag and planned paths. Confirm & Create (`POST /api/workspace/init/apply` → `init_workspace`) creates a workspace or overwrites managed metadata, then selects it. The browser always skips AWS validation and uses profile auth. Preview rerenders the form from defaults, and apply reads current form fields, so it can send values different from the preview. New local setup with user-owned paths and replacement intent. Registry registration is separate. [Setup](../workbench/src/lza_workbench/interfaces/web/static/js/setup.js) · [Initialization](../workbench/src/lza_workbench/workspace/initialize.py)

### Setup · Import Existing Workspace

The Import tab takes workspace/configuration paths, customer/profile/region/version/stack overrides, and skip-AWS, force and repair options.

- **Inspect** (`POST /api/workspace/import/discover` → `discover_import_workspace`) resolves paths and inspects local metadata to prefill missing fields. The success text can imply LZA file validation, which happens in Prepare.
- **Prepare** (`POST /api/workspace/import/prepare` → `prepare_workspace_import`) validates local LZA YAML/template structure, detects optional Git provenance, and attempts AWS identity and live installer/template discovery unless skipped. The `WorkspaceImportResult` preview shows workspace/configuration paths, customer/slug, stack status, Git provenance, already-imported flag, write paths and recommendations. Skipped/failed AWS discovery can still render “Not found in AWS.”
- **Confirm & Apply** (`POST /api/workspace/import/apply` → `apply_workspace_import`) writes affected Workbench metadata and any captured installer template. It selects the imported workspace. The browser rebuilds the form on preview, and apply consumes one process-held preparation with no identifier or repeat validation. Preparing a second import can replace the first preparation.

Adopting and repairing a specific disk directory is local setup. The registry can link the resulting workspace to a registered installation. [Setup](../workbench/src/lza_workbench/interfaces/web/static/js/setup.js) · [Import actions](../workbench/src/lza_workbench/workspace/import_workspace.py)

### Setup · Open Existing Workspace

The Open tab pre-fills the active path and calls `POST /api/workspace/open` → `load_workspace_context`, followed by the session switch. This needs a human-selected path and readable workspace metadata. The tab is selected inside Setup. The hash parser supports the Import deep link and otherwise starts on Create. Opening remains local setup. [Setup](../workbench/src/lza_workbench/interfaces/web/static/js/setup.js) · [Routing](../workbench/src/lza_workbench/interfaces/web/static/js/app.js)

### Overview · Context, readiness, workload cards, and Danger Zone

`#/overview` displays the workspace path, profile, region/version, last refreshed, pending workspace actions, installer stack status and deployed version, configuration repository/local branch/dirty count/sync and the latest runs of both pipelines. The installer/configuration cards link to details and pipelines. Status responses are cached for 30 seconds. The pipeline endpoints cache snapshots for 10 seconds and diagnostics for 15 seconds. Danger Zone expands a link to Uninstall. Links, copy and expansion are browser-only. “Initialize Configuration” leads to Configuration Details, which has no initialization control.

Load, Refresh, and visible-page refresh every 45 seconds use `GET /api/status` → `get_root_status_workflow` → `RootStatusResult`. The workflow combines workspace files/Git and readiness with AWS installer, repository and pipeline observations, falling back to recorded values when offline. A live read can update observations/attempts in an existing `.lza/state.json`. Persistence errors and background refresh failures are suppressed. Use existing central snapshots for headlines. The target-only collector supports a pure AWS refresh job. Readiness, Git and local sync detail need a local job. [Overview](../workbench/src/lza_workbench/interfaces/web/static/js/overview.js) · [Collector](../workbench/src/lza_workbench/status/observer.py)

### Installer · Stack, saved settings, drift, pipeline, and parameters

`GET /api/status/installer` calls `get_installer_status_workflow` plus `get_installer_parameters_schema(all_fields=True)`. `InstallerStatusResult` combines live CloudFormation/SSM/pipeline data or recorded state with `WorkspaceConfig`. Cards show deployed stack status/ID/version/timestamp, alignment with recorded metadata, saved engine/config source, prefix, account emails, Control Tower, approval, and the installer pipeline summary/link. Saved-versus-deployed comparison includes parameter drift. `InstallerForm` provides template-derived defaults and constraints for the editable settings. Loading the form can download, replace, or rewrite the local installer template. A form schema error can fail the whole status call.

- **Save Settings** (`POST /api/installer/settings` → `apply_installer_settings`) validates form values and writes workspace YAML and template metadata/state. Local template resolution may write/download files. It makes no AWS service change.
- **Discard unsaved edits** prompts and resets the browser form. Navigating or refreshing with dirty settings also prompts. No HTTP route.
- **Restore deployed settings** (`POST /api/installer/reset` → `reset_installer_settings`) confirms local replacement, reads CloudFormation/SSM, resolves the local template, and writes config/state. The button requires live deployed parameters and drift, but execution can fall back to recorded parameters and return the same success message.
- **Preview Deployment Plan** (`POST /api/installer/plan` → `plan_installer_workflow(dry_run=True)`) reads saved parameters, local/packaged template and digest, and inspects CloudFormation and applicable S3/source/secret data. A dirty form offers Save & Preview, Discard & Preview, or Cancel. The modal from `InstallerPlanResult` shows stack operation/status, source status, parameter diffs and applicable secret warning. It ends with a copyable CLI deployment command. The modal ignores AWS error/liveness, so an unobserved stack can appear as CREATE/DOES_NOT_EXIST. The artifact-bucket action is calculated but omitted by the serializer.

The registry covers stack/version and pipeline headlines. The rest needs local jobs for template-backed detail, preview, and settings writes. Installer deployment itself is absent, as recorded in the Web TODO. [Installer view](../workbench/src/lza_workbench/interfaces/web/static/js/installer.js) · [Routes](../workbench/src/lza_workbench/interfaces/web/status.py) · [Template retrieval](../workbench/src/lza_workbench/installer/templates/retrieval.py)

### Configuration · Local files, provider, Git, sync/history, pipeline, and transfer dialogs

`GET /api/status/config` → `get_config_status_workflow` supplies `ConfigurationStatusResult` from workspace settings/state, files and Git, plus live AWS observations when available. The cards show the configuration directory, YAML count, and template origin/drift. Other cards cover S3 bucket/archive, CodeCommit branch/clone, CodeConnection or Git target details, local branch/HEAD/remote/dirty state, sync summary and ahead/behind or digests, last push/pull and recorded execution/ETag, and the configuration pipeline. Recommendations appear above the cards. Git sync compares local tracking refs without fetching. The UI duplicates CodeCommit name/branch and renders missing S3 versioning/encryption values as Disabled. The central snapshot covers repository identity and pipeline headline, with a new local job for the rest.

- **Pull** (`POST /api/config/pull/prepare` → `prepare_config_pull`; `POST /api/config/pull/apply` → `apply_config_pull`): preview resolves the destination and assesses local overwrite/stash risk. Apply downloads/extracts S3 or clones/initializes/syncs Git, can change Git settings and working files, and records the transfer. CodeConnection pull uses the existing Git remote or a configured repository URL for a new checkout.
- **Push** (`POST /api/config/push/prepare` → `prepare_config_push`; `POST /api/config/push/apply` → `apply_config_push`): preview checks local prerequisites and warns about overwriting unverified remote S3 state for an imported workspace. Apply packages/uploads S3 or pushes a clean, committed Git branch, then records the transfer. Git push can set a remote or CodeCommit helper. Both transfers need AWS for S3/CodeCommit or Git credentials for other Git providers.
- **Deploy** uses Push preview, then `POST /api/config/deploy` → `deploy_configuration_workflow(watch=False)`. After Push, the workflow starts the AWS pipeline if enabled in workspace settings. Success offers a monitor link pinned to the returned execution ID. A start failure can follow a completed push. HTTP exposes the error text without the feature’s structured partial result.

Dialogs show target/provider and available branch/file count, add an overwrite checkbox when the assessment reports risk, and show busy text, result or Retry. The transfer request does not stream progress or logs. Apply sends `overwrite_confirmed=true` only when the overwrite checkbox was shown and checked. The workflow reassesses without binding approval to the previewed state. Deploy borrows Push wording and its preview does not say whether the pipeline will start. These are new local jobs, with separate AWS execution tracking after Deploy returns. [Configuration view](../workbench/src/lza_workbench/interfaces/web/static/js/configuration.js) · [Pull](../workbench/src/lza_workbench/configuration/pull.py) · [Push](../workbench/src/lza_workbench/configuration/push.py) · [Deploy](../workbench/src/lza_workbench/configuration/deploy.py)

### Installer and Configuration Pipelines · Execution, stages, and diagnostics

Both views share `GET /api/pipeline/snapshot` → `get_pipeline_snapshot_workflow`. `PipelineSnapshotResult` shows name/type/ARN, selected or latest execution ID, timing, live/recorded status, active/failed stage/action and available stage/action details and external links. Both hash routes accept an execution ID. The browser polls live nonterminal executions every three seconds. The view has no start/stop/approval controls or execution picker.

Failed executions automatically fetch `GET /api/pipeline/diagnostics` → `get_pipeline_diagnostics_workflow`. Load Failure Diagnostics retries when details did not load. `PipelineActionFailure` contains failed resource/action, root-cause category/message, build link and diagnostic text from CodePipeline/CodeBuild/CloudWatch Logs. Poll/fetch failures may appear only in the browser console. Offline diagnostics can return an empty list displayed as “No Root Cause Found.” In-flight callbacks can render after navigation because they lack a current-route check. The registry covers execution ID/status. Stage detail and diagnostics can be pure AWS jobs using explicit target and execution IDs. Today these routes resolve the pipeline via the workspace and can use local recorded state offline. [Pipeline view](../workbench/src/lza_workbench/interfaces/web/static/js/pipeline.js) · [Polling](../workbench/src/lza_workbench/interfaces/web/static/js/app.js) · [Pipeline actions](../workbench/src/lza_workbench/pipeline/status.py)

### Uninstall · Scope, inventory, and confirmation

Scope takes configured/all/custom regions, organization/explicit accounts/local profiles file, role name and installer/pipeline skip switches. `POST /api/uninstall/plan` → `resolve_uninstall_execution_context` (management-account verification) and `build_uninstall_plan` inventory AWS. It can read local global config for regions and a file for account/profile mappings. Discovery is synchronous with a spinner and retry/back on error.

The Local GUI currently reviews accounts, regions, stacks, buckets and retained resources.
`POST /api/uninstall/apply` checks the typed customer slug, rebuilds inventory and verifies the
reviewed digest before starting execution. For each enabled deletion type, an explicit selection
may only narrow the re-derived inventory. Unknown bucket names or retained-resource IDs return
HTTP 422 before execution. The digest covers the selected deletion scope. Current discovery
findings independently block apply unless the override is supplied, even if the digest still
matches. New progress records use account/region/name resume keys. Older progress
records can fall back to name-only matching. The process-wide execution flag and active workspace
used by progress reads still need coordination. These are source findings. [Local GUI apply](../workbench/src/lza_workbench/interfaces/web/uninstall.py#L147) · [Resume](../workbench/src/lza_workbench/workspace/uninstall/executor.py#L175)

The central migration offers read-only inventory and the terminal command
`lza uninstall --plan-digest <digest>`. The engineer runs it locally with the same reviewed scope
and CLI confirmation. The existing GUI execution route is transitional. Registry closure is a
separate action. [Job design](job-execution-design.md#3-confirmation-model)

### Uninstall · Execution monitor and final summary

`GET /api/uninstall/progress` → `load_or_init_progress` and `read_retained_resources_from_state` reads `.lza/uninstall-progress.json` and retained records. The UI polls at a selectable 2/5/10/15 seconds and shows stack-count progress, an activity list assembled from result arrays, and a final deletion tally. Leaving stops polling while the worker continues. Failed buckets, failed/remaining retained resources and the top-level error are in the response but omitted from the displayed activity/summary. The route reports INTERRUPTED if persisted status is IN_PROGRESS without a live thread, but the view only opens progress automatically if the thread is running. `POST /api/uninstall/reset` deletes the local progress file when idle and suppresses unlink failures. No GUI control calls it. Execution progress stays in the terminal in the target design. Resetting a local resume record belongs to local maintenance. [Monitor](../workbench/src/lza_workbench/interfaces/web/static/js/uninstall.js) · [Progress API](../workbench/src/lza_workbench/interfaces/web/uninstall.py)

The development-only `GET /api/dev/live-reload` streams static-file/server changes. It has no customer operation or migration job. [Development route](../workbench/src/lza_workbench/interfaces/web/dev.py)

## Action summary

**R** read-only, **M** mutating, **D** destructive. Incidental writes are noted. “Browser” and “Local setup” need no server-requested job.

| Screen | Action | Class | Needs | Proposed job type |
| --- | --- | --- | --- | --- |
| Shell / Welcome / Setup Open | Read active workspace, open/switch | R + session switch | Local files, path or recent selection | Central browse + local setup |
| Shell / Welcome / detail views | Navigate, expand, copy/open links; theme, dismiss banner, remove/clear recents | R / browser M | Browser input/confirmation; external SSO or console login if needed | Browser |
| Setup Create | Preview / create | R / M | Local files, form, apply confirmation | Local setup |
| Setup Import | Inspect / prepare / apply | R / R / M | Local files, Git if present, optional AWS on prepare, form and confirmation | Local setup |
| Overview | Load / refresh | R with local observation writes | AWS for live, local files/Git for workspace detail | Existing snapshot; pure AWS refresh; local job for readiness/sync |
| Installer | Load / refresh status and schema | R AWS; M if local template changes | AWS for live, template files or download | Existing headline plus local job |
| Installer | Save / discard edits / restore | M / browser-only / M | Local template/files, form/confirm; AWS attempted for restore | Local job except browser discard |
| Installer | Preview / save and preview | R with possible temporary template / M then R | AWS for live, local template/state, dirty-form choice | Local job |
| Configuration | Load / refresh | R | Local files/Git, AWS for live provider/pipeline | Existing headline plus local job |
| Configuration | Prepare Pull / Push / Deploy | R | Local files/Git; no live AWS required | Local job |
| Configuration | Apply Pull / Push | M | Local files, AWS for S3/CodeCommit or Git credentials, conditional confirmation, potentially long transfer | Local job |
| Configuration | Deploy | M | AWS, local files/Git, Push confirmation path, transfer plus potentially long pipeline | Local job and separate AWS monitoring |
| Pipelines | Snapshot / refresh / diagnostics | R | AWS for live; local files for current resolution/fallback; repeated polling and log reads | Existing headline plus pure AWS job |
| Uninstall | Discover / review | R | AWS, scope input, optional local files, potentially long discovery | Local job; pure AWS with explicit scope |
| Uninstall | Apply | D | AWS, local files, typed slug/selections, long-running progress | Terminal CLI |
| Uninstall | Progress / polling controls / leave | R | Local progress/state today, repeated polling, optional input | Terminal progress and later outcome reporting |
| Uninstall | Reset progress (API only) | D, local record | Idle lock and local progress file | Local maintenance |

## CLI capabilities absent from the GUI

| CLI action and feature entry | Class | Needs and behavior | Proposed job type |
| --- | --- | --- | --- |
| `installer deploy` · `prepare_installer_deployment` → `apply_installer_deployment` | M; D branch for ROLLBACK_COMPLETE replacement; R dry-run | Verified AWS target and local template, confirmation/force, long-running CloudFormation events. Manages the artifact bucket, uploads the template and persists workspace results. | Local job for non-destructive paths, terminal for replacement |
| `installer import` · `import_installer_workflow` | M; R preview | Live CloudFormation/SSM and pipeline reads; reconciles the deployed template, config and state on disk. Restore Settings overlaps with parameter reconciliation. | Local job |
| `config init` · `init_config_workflow` | M; D with force cleanup; R preview | Local workspace/template, may initialize Git and commit. Force cleans existing config before generation. No AWS credentials required. | Local setup, with force cleanup in the terminal |
| `pipeline start` · `start_pipeline_workflow` | M; R preview | AWS, explicit pipeline target. CLI uses workspace and records the start. Rejects active execution unless overridden. Returns without waiting. | Pure AWS job with explicit target and result ID; local job to preserve workspace recording |
| `pipeline watch` · `watch_pipeline_workflow`; inline watch in `config deploy` | R AWS; M for workspace observation write | AWS, optional execution ID, long-running terminal updates/diagnostics. GUI uses separate browser polling. | Pure AWS monitoring with explicit IDs; local job to preserve workspace recording |
| `registry publish` · `publish_workspace_snapshot` | M in registry; R AWS and dry-run | Local registry link, verified AWS target, registry token and outbound HTTPS for publish. | Worker publication; backend intake exists |
| CLI-only variants of shared operations | R / M / D per operation | Init supports role-ARN auth and identity check. Installer init has prompt-driven input, dry-run and no-save. Pull has download-only mode. CLI uninstall offers force, post-teardown cleanup prompts and terminal events. | Same mappings as the shared operations |

[CLI command definitions](../workbench/src/lza_workbench/interfaces/cli/main.py) · [CLI installer](../workbench/src/lza_workbench/interfaces/cli/installer.py) · [CLI uninstall](../workbench/src/lza_workbench/interfaces/cli/uninstall.py) · [Publication](../workbench/src/lza_workbench/interfaces/agent/publication.py)

## Migration order by risk

1. **Establish Registry Contract v2, then add `status.publish`.** Reuse customer status and history with observation age and latest outcome. Prove the outbound worker with one AWS read and publication path before adding other jobs.
2. **Add live reads and previews.** Start with explicit-target pipeline reads, then worker-local readiness, detail and plans. Include uninstall inventory as preview once partial scope can be reported. Decide worker authorization/routing, expired-credential results, timeouts and diagnostic redaction. Separate template materialization and observation writes from pure reads.
3. **Add local writes, configuration transfer, and pipeline start.** Start with settings save/restore, then pull, push and deploy. Require scoped worker credentials, central mutation recovery and shared workspace locking with CLI and Local GUI, plan-bound consent, and durable step results. Track “pushed, start failed” separately from “execution started.”
4. **Add non-destructive installer deployment.** Bind deployment to the reviewed stack and artifact plan. Require CloudFormation-specific recovery. Route stack replacement to the terminal.
5. **Complete the uninstall hand-off.** Carry the reviewed scope and digest into the terminal, retire the Local GUI apply path as it is replaced, and report confirmed outcomes when target-bound reporting is available.

## Multi-customer central behavior

- Use customer IDs for views and requests and keep generation scope internally where relevant. Several workspaces may refer to one installation. Select an eligible worker and bind its local installation mapping before execution. A reinstall gets a new installation identity.
- Keep path selection, profile names, role/credential resolution and local setup on the engineer’s machine. Show worker/binding availability centrally. Authorize the user and worker for the installation, and verify expected AWS account, region and resource identity before mutation.
- Distinguish installation observations, worker reachability/auth, local workspace readiness, job state and AWS pipeline state. Show capture scope/time and partial collection. Redact machine paths, credentials and sensitive diagnostic content before sending results.
- Scope previews and operation records to the customer and relevant generation. The worker polls outbound and reports durable results that survive navigation/reconnect. Local caches and the single-process uninstall lock cannot coordinate workers, users, tabs or CLI operations.
