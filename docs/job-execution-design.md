# Local Job Execution Design

This document defines the architecture for requesting LZA operations from the central frontend (`frontend/`) and executing them on an engineer's machine via a local Workbench worker (`lza worker`). Settled constraints:

- **Customer-centric model:** A customer has at most one `ACTIVE` LZA installation (an internal generation with a server-generated ID that is never typed by users). `lza-workspace.yaml`, the UI, and the API paths address `customer_id`. Expectations (`expected_management_account_id`, `expected_home_region`, `expected_installer_stack_name`) are set once at customer registration and copied to each generation; a different account or region means a different customer.
- **Generation lifecycle:** The server opens the first generation at customer registration; closes it when a confirmed uninstall is reported or when the administrator closes it manually (a vanished stack reported as `ABSENT` is evidence shown to the user and never closes a generation by itself); and opens a new generation automatically when no `ACTIVE` generation exists and a snapshot arrives with a new observed `stack_id`. If an `ACTIVE` generation exists and a snapshot arrives with a different `stack_id`, the server returns `409 Conflict` and asks to close the active generation first.
- **Credentials & local mapping:** The central server (`backend/` + PostgreSQL) keeps the customer registry and job metadata; it never holds AWS credentials or executes AWS operations. The local Workbench worker polls over outbound HTTPS and executes using the engineer's local AWS profile. The mapping `customer_id -> local workspace + AWS profile` remains on the engineer's machine and is never sent to the server.
- **Destructive operations & interfaces:** Destructive operations (deleting customer resources; currently only uninstall) are not worker jobs—the web UI runs a read-only plan job and hands the engineer `lza uninstall --plan-digest <digest>` for terminal execution. The `lza` CLI remains usable without the server; the Local GUI (`interfaces/web/`) remains until replaced; single administrator for now.

---

## Step 0: Verification of the Five Inventory Risks

### 1. One active workspace shared across Local GUI requests — **Confirmed**

- **Evidence:**
  - `workbench/src/lza_workbench/interfaces/web/app.py:41-45, 66-67`: `create_app()` instantiates a single `ActiveWorkspaceContext` shared across both status and uninstall routers.
  - `workbench/src/lza_workbench/interfaces/web/context.py:13-25`: `ActiveWorkspaceContext` holds mutable process-wide `workspace_dir`, `prepared_import`, and `_cache` without locking or request scoping.
  - `workbench/src/lza_workbench/interfaces/web/status.py:141-153, 187, 226, 231-235`: `POST /api/workspace/open`, `POST /api/workspace/init/apply`, and `POST /api/workspace/import/apply` mutate `context.workspace_dir` globally; `POST /api/workspace/import/prepare` overwrites `context.prepared_import`. All status, installer, configuration, and pipeline routes read `context.require_workspace_dir()`.
  - `workbench/src/lza_workbench/interfaces/web/uninstall.py:124-125, 135, 171, 203-206, 250, 297-301`: `_active_uninstall_lock` and `_is_uninstall_running` are module-level globals; `GET /api/uninstall/progress` and `POST /api/uninstall/reset` read whichever workspace is currently active in `ActiveWorkspaceContext`, even if an uninstall thread is running for another workspace.
- **CLI comparison:** **Local GUI only.** Each CLI invocation is scoped to `Path.cwd()` or explicit `target_dir`/`workspace_dir`.

### 2. Configuration apply sends overwrite consent even when the preview showed no warning — **Confirmed**

- **Evidence:**
  - `workbench/src/lza_workbench/interfaces/web/static/js/configuration.js:394-435, 496`: When `prep.requiresConfirmation` is `false`, no confirmation checkbox is rendered, yet the execute handler unconditionally sends `applyFn({ overwriteConfirmed: true })` for Pull, Push, and Deploy.
  - `workbench/src/lza_workbench/interfaces/web/status.py:310-345`: `POST /api/config/pull/apply`, `POST /api/config/push/apply`, and `POST /api/config/deploy` pass `overwrite_confirmed` directly to `apply_config_pull`, `apply_config_push`, and `deploy_configuration_workflow`.
  - `workbench/src/lza_workbench/configuration/pull.py:137-150` and `workbench/src/lza_workbench/configuration/push.py:125-139`: `apply_config_pull` and `apply_config_push` re-run `prepare_config_*` without comparing against a preview digest; `overwrite_confirmed=True` silently authorizes any overwrite risk that appeared after preview.
- **CLI comparison:** **Local GUI only** for unconditional consent. `workbench/src/lza_workbench/interfaces/cli/configuration.py:229-238` (push) and `:300-310` (pull) set `overwrite_confirmed=True` only when `preparation.confirmation_message` is non-empty, `interactive=True`, and `typer.confirm(..., default=False)` returns true; `config_deploy_command` (`:357-362`) leaves `overwrite_confirmed=False`. Neither interface binds apply to a preview digest.

### 3. Uninstall can hide partial discovery failures and rebuilds the deletion set after the user confirmed — **Confirmed**

- **Hidden partial discovery failures (both CLI and Local GUI):**
  - `workbench/src/lza_workbench/workspace/uninstall/inventory.py:93-94`: `resolve_target_regions` catches `Exception` parsing `global-config.yaml` and falls back silently to `[target.home_region or "us-east-1"]`.
  - `inventory.py:170-171, 195-210`: `_discover_organization_accounts` catches `Exception` and returns `[]`, causing `resolve_target_accounts` to fall back silently to the management account alone (omitting member accounts).
  - `inventory.py:280-281`: `_inspect_account_region` catches `Exception` on `get_stack_resources`, silently omitting retained resources for that stack.
  - `inventory.py:295-297`: catches `Exception` on `list_matching_stacks`, silently omitting all stacks for that `(account, region)`.
  - `inventory.py:322-323`: catches `Exception` on `list_buckets_by_prefix`, silently omitting all buckets for that `(account, region)`.
  - `inventory.py:404-405`: `build_uninstall_plan` catches `Exception` from `future.result()` (e.g., cross-account role assumption or profile failures), silently dropping the `(account, region)` pair.
  - `UninstallPlan` carries no discovery-failure or skipped-scope fields.
- **Rebuilding the deletion set after confirmation (Local GUI only):**
  - **What is reviewed:** `POST /api/uninstall/plan` (`interfaces/web/uninstall.py:131-165`) runs `build_uninstall_plan` and returns serialized `accounts`, `regions`, `stacks`, `s3Buckets`, and `retainedResources`. The user selects `selected_bucket_names` / `selected_retained_ids` and types the customer slug.
  - **What is deleted:** `POST /api/uninstall/apply` (`interfaces/web/uninstall.py:167-235`) re-runs `build_uninstall_plan` (`:224-228`) from the apply payload's scope fields:
    - **Stacks:** The newly built `plan.stacks` is passed unfiltered to `execute_uninstall` (`:211-217`) and deleted (`executor.py:160-172`). Any newly created stack, stack in a previously unreachable account/region, or stack from modified scope fields is deleted unreviewed.
    - **S3 buckets:** Filtered by `selected_bucket_names` only when `delete_s3_buckets` is true and `selected_bucket_names is not None` (`interfaces/web/uninstall.py:230-232`); if `None`, all newly discovered buckets are deleted.
    - **Retained resources:** All rebuilt `plan.retained_resources` are persisted (`executor.py:337-353`), then filtered by `selected_physical_ids` (physical ID only, `retained.py:220-224`) when `delete_retained_resources` is true.
  - **CLI comparison:** `interfaces/cli/uninstall.py:288-326` calls `build_uninstall_plan` once (`:288`), renders it (`:294`), confirms it (`:306`), and passes that same in-memory `plan` to `execute_uninstall` (`:320`). CLI does not rebuild after confirmation. (Both interfaces share `executor.py:161`, which deduplicates resume by `stack_name` alone across accounts/regions.)

### 4. Status reads can write local state or replace template files — **Confirmed**

- **Exact local writes triggered by status endpoints/commands:**
  1. **`.lza/state.json` write during root status (CLI and Local GUI):** `workbench/src/lza_workbench/status/observer.py:293-309` (`get_root_status_workflow`) updates installer stack and pipeline observations/attempts via `update_workspace_state` -> `_persist_live_observations` (`:60-180`) whenever `is_live`, `workspace_dir is not None`, and `.lza/state.json` exists, suppressing exceptions (`:308-309`). Triggered by Local GUI `GET /api/status` (`interfaces/web/status.py:245`, including 45-second auto-refresh) and CLI `lza status` (`interfaces/cli/status.py:187`). Not triggered by `lza registry publish` (`interfaces/agent/publication.py:97`), which passes `environment_target` with `workspace_dir=None`.
  2. **Installer template download, version-mismatch backup & replacement, and in-place `SendAnonymizedData` rewrite during installer status (Local GUI only):** `interfaces/web/status.py:268` (`GET /api/status/installer`) calls `get_installer_parameters_schema(target_dir=target, all_fields=True)` with default `dry_run=False`. `workbench/src/lza_workbench/installer/initialize.py:101` calls `resolve_installer_template(..., dry_run=False)`. In `workbench/src/lza_workbench/installer/templates/retrieval.py:142-169, 172-190, 220-237` (when `source == "amazon"`), this downloads and writes a missing template (`:153, 80-81`), backs up and overwrites the existing template on version mismatch (`:162-165, 121-122`), and rewrites `SendAnonymizedData` in place (`:180-182, 228-237`).
  3. *(Related temp-file write on plan preview, CLI and Local GUI)*: `plan_installer_workflow` (`installer/plan.py:168`) passes `dry_run=True` (`mutate_in_place=False`), avoiding workspace mutation, but writes a modified template copy under `<tempdir>/lza-workbench-installer-templates/` (`retrieval.py:183-188`) when `SendAnonymizedData` differs.
- **Pure read-only workflows (no local writes observed):** `get_installer_status_workflow`, `get_config_status_workflow`, `get_pipeline_snapshot_workflow`, `get_pipeline_diagnostics_workflow`.
- **CLI comparison:** `lza status` performs write #1. `lza status installer` (`interfaces/cli/status.py:434-440`) does not call `get_installer_parameters_schema` and performs no writes. `lza status config` and `lza registry publish` perform no local writes.

### 5. Configuration push can succeed before pipeline start fails — **Confirmed**

- **Evidence:** `workbench/src/lza_workbench/configuration/deploy.py:90-120` executes `apply_config_push` (`:92-101`) then `start_pipeline_workflow` (`:109-115`). If `start_pipeline_workflow` raises `LzaError` (e.g., pipeline already `InProgress` at `pipeline/start.py:123-127` or IAM/API failure), `ConfigDeployError` is raised carrying `push_result`.
- **What is recorded:**
  - `.lza/state.json` already has `last_push` and sync baseline committed (`configuration/push.py:272-288` for S3; `:383-392` for Git); S3 also persists `repo_cfg.bucket` to `lza-workspace.yaml` if unset (`push.py:258-260`). No pipeline start record is written. (A secondary partial-failure window exists in `pipeline/start.py:129-150` if AWS start succeeds but `.lza/state.json` write fails.)
  - Local GUI (`interfaces/web/status.py:337-366` + `app.py:59-64`) does not catch `ConfigDeployError`; HTTP 422 returns only the error string and discards structured `push_result`.
  - CLI (`interfaces/cli/configuration.py:363-365`) renders `exc.result` (showing Step 1 push succeeded) before re-raising.
- **What a retry does:**
  - Local GUI (`configuration.js:553-555`) re-enables `"Retry Deploy Configuration"` and re-calls `POST /api/config/deploy`, re-running the full push (for S3: re-zips current local files and uploads a new object version; for Git: re-pushes current branch). Local GUI has no standalone "Start Pipeline" control.
  - CLI re-running `lza config deploy` also re-runs push; CLI users can recover manually with `lza pipeline start`.
- **CLI comparison:** **Both CLI and Local GUI** share the uncheckpointed split workflow and full-repush-on-retry; Local GUI additionally discards structured partial results and lacks standalone pipeline start.

### Confirmed Defects Summary

| Defect | Where | Interfaces affected | Severity | What a fix must guarantee |
|---|---|---|---|---|
| 1. Process-global active workspace & uninstall lock | `interfaces/web/{app,context,status,uninstall}.py` | Local GUI | High | Scope all workspace context, caches, preparations, and execution locks to `customer_id` (and job ID), never process globals. |
| 2. Unconditional overwrite consent in config apply | `interfaces/web/static/js/configuration.js`, `configuration/{pull,push}.py` | Local GUI (consent); CLI (digest binding) | High | Send `overwrite_confirmed=true` only when explicitly checked; bind apply to a preview digest so new conflicts abort apply. |
| 3a. Uninstall hides partial discovery failures | `workspace/uninstall/inventory.py` | CLI & Local GUI | Critical | Surface per-account/region/API discovery failures explicitly in the plan; block unconfirmed apply when scope discovery is incomplete. |
| 3b. Uninstall rebuilds deletion set after confirmation | `interfaces/web/uninstall.py`, `workspace/uninstall/executor.py` | Local GUI (rebuild); CLI & Local GUI (resume key) | Critical | Bind execution to the confirmed `plan_digest` and exact `(account_id, region, stack_name)` / bucket / retained-resource tuples; abort on drift; key resume by `(account_id, region, stack_name)`. |
| 4. Status reads write `.lza/state.json` or replace templates | `status/observer.py`, `interfaces/web/status.py`, `installer/{initialize.py,templates/retrieval.py}` | CLI & Local GUI (`.lza/state.json`); Local GUI (templates) | Medium | Make all status/preview reads side-effect-free on workspace files by default; separate explicit state sync or template download into mutating actions. |
| 5. Config deploy partial failure drops state / re-pushes on retry | `configuration/deploy.py`, `interfaces/web/status.py`, `configuration.js` | CLI & Local GUI | Medium | Persist per-step outcomes (`push_config` succeeded, `start_pipeline` failed); expose structured partial results and retry only the uncompleted step. |

---

## Design

### 1. Job Model

- **Options:**
  1. **Single flat job record (`queued -> running -> succeeded/failed`) with `awaiting_confirmation` pause state:** A single job pauses mid-flight until a human confirms.
  2. **Linked `plan` -> `apply` job pair with per-step records (`job_steps`):** Preview/plan is a completed read-only job producing a durable plan record; apply is a separate job referencing `plan_id` + `plan_digest`.
  3. **In-memory saga on worker:** Multi-step state held in worker memory only.
- **Recommendation & reason:** **Option 2 (linked `plan` -> `apply` jobs with `job_steps`).** Keeping confirmation between two discrete jobs avoids holding server locks or worker leases across indefinite human review. Recording `job_steps` on the server solves Risk 5 cleanly: `config.deploy` records `push_config=succeeded` and `start_pipeline=failed` with `status=partially_completed`.
- **Customer & generation scoping:** Jobs address `customer_id` (and the server attaches the customer's current `ACTIVE` internal `generation_id` when relevant).
- **States:**
  - Job states: `queued`, `claimed`, `running`, `succeeded`, `failed`, `partially_completed`, `interrupted`, `cancelled`, `expired`.
  - Step states (`job_steps`): `pending`, `running`, `succeeded`, `failed`, `skipped`.
  - Step fields: `step_name`, `step_order`, `status`, `started_at`, `finished_at`, `output_summary`, `error_code`, `error_message`.
- **Idempotency & retry:**
  - Enqueue accepts client `idempotency_key` enforced via unique index on `(customer_id, idempotency_key)`.
  - Read-only jobs retry by creating a new job (`retry_of_job_id`).
  - Mutating jobs **never** implicitly repeat completed steps. A `partially_completed` `config.deploy` offers an explicit follow-up `pipeline.start` job; an `interrupted` job requires a fresh `plan` rather than automatic re-run.
- **Failure modes:**
  - Worker crashes mid-step: lease expires, job becomes `interrupted`, unconfirmed step status remains `running`/`pending`, preventing blind retry.
  - Duplicate click in frontend: `idempotency_key` returns the existing job instead of enqueuing a second mutation.

### 2. Worker Protocol

- **Options:**
  1. **Outbound HTTPS short-polling with lease + heartbeat:** Worker polls `POST /api/v1/worker/jobs/claim` (3–5s jittered interval when idle), renews via `heartbeat`, streams logs, and posts completion.
  2. **Outbound HTTPS long-polling (25–30s held connections).**
  3. **Outbound WebSockets.**
- **Recommendation & reason:** **Option 1 (HTTPS short-polling with lease + heartbeat).** It matches the existing `httpx2` outbound HTTPS pattern in `interfaces/agent/publication.py`, works behind corporate proxies/NAT without stateful connection management in FastAPI/Uvicorn, and keeps latency under 5 seconds for interactive operations.
- **Protocol details:**
  - **Claim & lease:** `POST /api/v1/worker/jobs/claim` sends `worker_id`, `worker_label`, `protocol_version`, `workbench_version`, `customer_ids[]`, `allowed_job_types[]` (read-only and non-destructive mutating jobs only). Server atomically claims the oldest eligible `queued` job (`FOR UPDATE SKIP LOCKED`) and returns `job_id`, `lease_token`, `lease_expires_at` (60s TTL), and job payload.
  - **Heartbeat & progress:** `POST /api/v1/worker/jobs/{job_id}/heartbeat` every 20s with `lease_token` and optional `step_name`, `progress_current`, `progress_total`, `message`.
  - **Log streaming:** Append-only `POST /api/v1/worker/jobs/{job_id}/logs` with `lease_token`, `seq` (monotonic int), `stream` (`stdout`/`stderr`/`event`), `chunk` (max 32 KiB/request, 1 MiB/job cap), `timestamp`. Worker redacts secrets/paths before upload; server scrubs again on intake.
  - **Completion:** `POST /api/v1/worker/jobs/{job_id}/complete` with `lease_token`, terminal `status`, `steps[]`, `result_summary`, `plan_record` (for plan jobs), `error_code`, `error_summary`. Idempotent on `(job_id, lease_token)`.
  - **Crash detection:** Server sweeper marks `claimed`/`running` jobs with `lease_expires_at < now()` as `interrupted`, releases the per-customer lock, and rejects late heartbeats/completions with `409 Conflict` (`LEASE_EXPIRED`).
  - **Identity & auth:** Single-admin phase uses `REGISTRY_ADMIN_TOKEN` bearer auth (via `load_registry_token`) plus client-supplied `worker_id` (UUID) and `worker_label`. Multi-worker phase replaces shared bearer auth with per-worker scoped tokens bound to `(worker_id, owner_user_id)`, separate from web SSO/OIDC user sessions.
  - **Version compatibility:** `protocol_version: 1` and `supported_job_types: {job_type: schema_version}` sent on claim; server skips jobs whose `job_schema_version` the worker does not support. Dual Pydantic models + contract test follow `docs/registry-contract.md`.
- **Failure modes:**
  - Network blip > 60s during long CloudFormation run: lease expires and server marks `interrupted`; worker receives `409` on next heartbeat, aborts further local steps cleanly, and logs local audit state.
  - Oversized log flood from CodeBuild diagnostics: worker truncates at 1 MiB/job and marks `logs_truncated=true`.

### 3. Confirmation Model

- **Options:**
  1. **Boolean `overwrite_confirmed` flag on apply** (current Local GUI pattern).
  2. **Server-stored `job_plans` record with Workbench-computed `plan_digest` + `expires_at` for non-destructive mutating jobs, and terminal-only CLI hand-off (`--plan-digest`) for destructive operations.**
  3. **Worker execution of destructive jobs with interactive terminal acceptance.**
- **Recommendation & reason:** **Option 2.** Non-destructive mutating jobs get safe web review bound to a Workbench-computed digest, while destructive operations (deleting customer resources; currently only uninstall) stay out of the worker entirely and require direct engineer execution in the terminal.
- **Contract:**
  - **Digest ownership:** `plan_digest` is defined and computed **only** by Workbench (`workspace/uninstall/models.py` and feature plan modules). The server stores and displays `plan_digest` and **never** computes it.
  - **Non-destructive mutating worker jobs:** A `*.plan` / `*.prepare` job persists a `job_plans` row: `plan_id`, `customer_id`, `job_type`, `plan_digest`, `plan_summary`, and `expires_at` (15m for config/installer). Enqueueing `*.apply` requires `plan_id` and `plan_digest`. Server records `confirmed_by`, `confirmed_at`, and rejects expired or mismatched plans (`409`/`422`). Before mutating AWS or local files, the worker re-derives the current plan/assessment and computes its digest; if `recomputed_digest != plan_digest`, the worker aborts with `PLAN_DRIFT` and marks the job `failed`.
  - **Destructive operations (currently only uninstall):** Destructive operations are **not** worker jobs. The web UI runs the read-only `uninstall.plan` job, displays the reviewed plan, `plan_digest`, and any discovery findings, and hands the engineer `lza uninstall --plan-digest <digest>` to run in their own terminal. The CLI re-derives the plan locally, aborts on any difference, enforces discovery-findings rules and typed `customer_slug` confirmation, executes locally, and reports the outcome when the server is reachable.
  - **Open question for owner:** Whether `installer.deploy` replacing a stack from `ROLLBACK_COMPLETE` is treated as destructive (terminal-only) or a worker job remains open.
  - **Actor separation:** Web user confirms (`confirmed_by` in `job_plans` / `jobs`); worker owner executes non-destructive jobs (`executed_by_worker_id`), and the engineer executes destructive operations directly in their terminal.
- **How this closes Risks 2 and 3:**
  - **Risk 2:** The `config.pull.prepare` / `config.push.prepare` plan hashes `requires_confirmation` and `confirmation_reason`. If no warning existed at preview, `overwrite_confirmed` is `false`. If a local edit or remote change introduces a conflict before apply, `recomputed_digest` differs and the worker aborts with `PLAN_DRIFT`.
  - **Risk 3:** `uninstall.plan` surfaces structured `discovery_findings` when any account/region/API fails and computes `plan_digest` over the exact `(account_id, region, stack_name, stack_id)`, `s3_bucket`, and `(account_id, region, resource_type, physical_id)` deletion set. Because `uninstall.apply` does not exist on the worker, the server can never execute a rebuilt deletion set; the engineer runs `lza uninstall --plan-digest <digest>` in their terminal, which re-derives locally, aborts on drift, blocks on incomplete discovery unless `--allow-incomplete-discovery` is explicitly passed, and keys resume by `(account_id, region, stack_name)`.
- **Failure modes:**
  - Plan expires while engineer reviews: apply is rejected (`PLAN_EXPIRED`); user re-runs preview.
  - Legitimate background change between plan and apply (or before terminal `lza uninstall --plan-digest`): `PLAN_DRIFT` aborts safely without partial mutation.

### 4. Concurrency

- **Options:**
  1. **Queue multiple mutating jobs per customer and serialize on worker.**
  2. **Server-side exclusive mutating lock per customer (partial unique index), concurrent read-only jobs, `409 Conflict` on overlapping mutation.**
  3. **Global single-job lock across all customers.**
- **Recommendation & reason:** **Option 2 (per-customer mutating lock with `409 Conflict`).** Queuing a second mutation before the first finishes is dangerous when the second mutation's `plan_digest` was computed before the first ran. Read-only jobs (`status.publish`, `pipeline.snapshot`, `*.plan`) do not mutate state and run concurrently.
- **Mechanics:**
  - PostgreSQL partial unique index on `jobs(customer_id)` where `job_class = 'mutating' AND status IN ('queued', 'claimed', 'running')`. Concurrent mutating enqueue fails immediately with `409 Conflict` citing the active `job_id`.
  - Lease expiry transitions a crashed mutating job to `interrupted`, releasing the index lock so recovery or a fresh plan can proceed.
  - Worker also acquires local `state_file_lock` (`workspace/persistence.py`) around `.lza/state.json` writes.
  - **Direct CLI operations:** The server cannot lock standalone CLI runs (including terminal `lza uninstall --plan-digest`). If a CLI change alters local files, Git, S3, or AWS between a web `plan` and `apply`, the worker's `plan_digest` re-derivation catches the drift and aborts. AWS changes made directly via CLI surface in **Observed Changes** (`actor: "unknown"` unless correlated via Topic 9).
- **Failure modes:**
  - Stale browser tab tries to submit a second deploy: `409 Conflict` prevents duplicate execution.
  - CLI `lza config push` runs concurrently with a worker `config.push`: `state_file_lock` serializes `.lza/state.json`; remote S3/Git race is caught by ETag/Git fast-forward check.

### 5. Local Mapping and Identity

- **Options:**
  1. **Auto-scan a root directory for `lza-workspace.yaml` files on worker startup.**
  2. **Explicit local mapping file `~/.config/lza-workbench/worker.yaml` (mode `0600`) managed via `lza worker bind`.**
  3. **Store workspace paths on the central server.** (Rejected by settled constraints.)
- **Recommendation & reason:** **Option 2 (`~/.config/lza-workbench/worker.yaml`, mode `0600`).** Multiple workspaces on disk can link to the same `customer_id`; explicit binding avoids ambiguous directory scans and keeps local paths and AWS profiles strictly off the server (matching `registry-token` permissions in `workspace/registry_credentials.py`).
- **Mapping & verification:**
  - `worker.yaml` stores `worker_id`, `worker_label`, `registry_url`, `default_allowed_job_types[]`, and `customers: {customer_id: {workspace_dir, aws_profile?, role_arn?, allowed_job_types?}}`.
  - Before every AWS-touching job, the worker loads `lza-workspace.yaml`, checks `registry.customer_id == job.customer_id`, checks `aws.account_id == job.expected_management_account_id` and `aws.region == job.expected_home_region`, resolves `AwsExecutionContext`, and calls `verify_customer_aws_context()` (`workspace/target_verification.py`).
  - **Server job payload allowlist:** `job_id`, `customer_id`, `generation_id` (server-internal active generation, optional), `job_type`, `job_schema_version`, `job_class`, `expected_management_account_id`, `expected_home_region`, `expected_installer_stack_name`, `plan_id`, `plan_digest`, `parameters` (allowlisted domain fields only). **Never** AWS profiles, role ARNs, credentials, tokens, or local filesystem paths.
- **Failure modes:**
  - Unbound `customer_id`: worker only claims `customer_ids` present in `worker.yaml`, so unmapped customers stay `queued` until a bound worker polls (or surface "no eligible worker online").
  - Wrong AWS SSO session active locally: `verify_customer_aws_context()` fails immediately before any AWS read/write; job fails with `AWS_CONTEXT_MISMATCH`.

### 6. Trust Boundary

- **Threat:** A compromised, misconfigured, or buggy central server enqueues unauthorized mutating or destructive jobs targeting customer AWS accounts.
- **Safeguards evaluated:**
  1. **No destructive worker jobs:** The worker never accepts or implements destructive jobs (deleting customer resources; currently only uninstall), removing remote-triggered deletion from the worker attack surface entirely.
  2. **Worker-side job-type allowlist:** `worker.yaml` defaults to read-only job types (`status.publish`, `pipeline.snapshot`, `pipeline.diagnostics`, `*.plan`). Server cannot force a worker to run a job type not enabled locally.
  3. **Workbench-only `plan_digest` verification & target pinning:** Worker refuses any `apply` job whose `plan_digest` does not match local/AWS re-derivation or whose target account/region mismatches `lza-workspace.yaml` and `verify_customer_aws_context()`.
- **Recommendation & minimum for first release:**
  - **Minimum for first slice (`status.publish`):** Strict worker-side `allowed_job_types` defaulting to `["status.publish"]`, `verify_customer_aws_context()` target pinning, HTTPS-only non-loopback transport, and `0600` file-permission checks on `worker.yaml` and `registry-token`.
  - **Open question for owner:** Whether `installer.deploy` replacing a stack from `ROLLBACK_COMPLETE` requires terminal-only execution or a worker safeguard remains to be decided before Phase 4.
- **Failure modes:**
  - Compromised server injects an unapproved or destructive job type: worker refuses to claim or execute it (`JOB_TYPE_NOT_ALLOWED`).

### 7. Observation Versus Persistence

- **Options:**
  1. **Keep incidental `.lza/state.json` writes in `get_root_status_workflow` for all callers.**
  2. **Disable `.lza/state.json` writes everywhere by default.**
  3. **Keep `.lza/state.json` as the local cache, offline status source, and uninstall resume journal; keep current CLI/Local GUI behavior by default (`persist_observations: bool = True`), and pass `persist_observations=False` on agent and worker paths.**
- **Recommendation & reason:** **Option 3.** `.lza/state.json` remains the local cache, offline status fallback, and durable journal for resuming interrupted uninstalls. The server never writes to `.lza/state.json` and there is no two-way sync: data flows **one way** from the engineer's machine to the server, with a local outbox for unsent snapshots and operation results when the server is unreachable (a later item, not the first slice).
- **First-slice reuse:** `interfaces/agent/publication.py` already collects status using an explicit `CustomerEnvironmentTarget` (`workspace_dir=None`), which skips `.lza/state.json` writes. Adding `persist_observations: bool = True` to `get_root_status_workflow` (`status/observer.py`) preserves existing CLI and Local GUI behavior while letting the agent and worker enforce read-only execution (`persist_observations=False`), and the first slice reuses `interfaces/agent/publication.py` directly.
- **Template reads:** `get_installer_parameters_schema` (`installer/initialize.py`) and `plan_installer_workflow` (`installer/plan.py`) should read templates without modifying workspace files during read/preview jobs.
- **Operations that legitimately update local state:**
  - Local setup/maintenance: `lza init`, `lza import`, `config.init`, `lza uninstall` (including `uninstall.reset`).
  - Explicit mutating worker jobs: `installer.settings.save`, `installer.settings.reset`, `installer.import`, `installer.deploy`, `config.pull`, `config.push`, `config.deploy`, `pipeline.start`.
- **Reporting:** Mutating job results include `local_state_updated: bool` and `local_state_summary: list[str]` (logical section names such as `["configuration.last_push", "pipelines.configuration"]`, never filesystem paths).
- **Failure modes:**
  - `.lza/state.json` write fails after AWS mutation succeeds: worker marks job `partially_completed` / `succeeded_with_warning` and reports the local persistence error without hiding the AWS execution ID.

### 8. What the Server May Store from Jobs

- **Options:**
  1. **Store full unredacted CLI/worker stdout, raw exceptions, and full local configs.**
  2. **Store structured job/step metadata, allowlisted parameters/results, sanitized error summaries, and redacted bounded log chunks with TTL.**
- **Recommendation & reason:** **Option 2.** Operational debugging needs logs and errors, but raw AWS/env output can leak credentials, local paths, or customer data.
- **Storage & retention policy:**
  - **Stored:** `job_id`, `customer_id`, `generation_id` (internal), `job_type`, `job_class`, `status`, `plan_id`, `plan_digest`, `confirmed_by`, `executed_by_worker_id`, `steps[]`, allowlisted `parameters` and `result_summary`, classified `error_code`, sanitized `error_summary` (≤500 chars), and `job_logs` chunks (`seq`, `stream`, `chunk`, `created_at`; 32 KiB/chunk, 1 MiB/job cap).
  - **Redaction (worker before send + server defense-in-depth):** Strip AWS access keys (`AKIA...`/`ASIA...`), STS session tokens, `Authorization: Bearer` values, caller IAM user/role ARNs, local filesystem paths (`/Users/...`, `C:\...`), and AWS profile names.
  - **Retention:** `job_logs` pruned after **30 days**; structured `jobs` / `job_steps` / `job_plans` metadata retained for **180–365 days** (or customer/generation lifetime).
  - **Difference from snapshots:** Snapshots (`docs/registry-contract.md`) are permanent, strictly allowlisted AWS resource observations with zero logs or raw errors, used to derive customer active-generation freshness and **Observed Changes**. Jobs are operational audit records and never directly alter customer resource state except by triggering a `status.publish` snapshot.
- **Failure modes:**
  - Novel secret format in tool stderr: server-side regex scrubber catches common token patterns; worker avoids printing `os.environ` or raw boto3 debug headers.

### 9. Direct CLI Operations

- **Options:**
  1. **Never report standalone CLI operations to the server.**
  2. **Optional, best-effort, non-blocking operation report (`POST /api/v1/customers/{customer_id}/operations`) when `registry` link and token are configured (deferred past the first slice; pairs with the one-way local outbox).**
  3. **Require server reachability before running CLI mutations.** (Rejected by settled constraint: CLI stays usable without server.)
- **Recommendation & reason:** **Option 2 (best-effort, non-blocking reporting with `--no-report` opt-out, deferred past the first slice).** It enables correlating **Observed Changes** with CLI actions—and lets a confirmed `lza uninstall --plan-digest <digest>` close the customer's `ACTIVE` generation—without ever blocking offline or air-gapped CLI usage.
- **Reported payload fields:** `operation_id` (UUID), `source: "cli"`, `customer_id`, `operation_type` (e.g., `config.deploy`, `installer.deploy`, `uninstall`), `status` (`succeeded`/`failed`/`partially_completed`), `started_at`, `finished_at`, `workbench_version`, and `correlation_ids` (`pipeline_execution_id`, `stack_id`, `s3_etag`, `s3_version_id`, `git_commit_sha`).
- **Correlation with Observed Changes:** Backend matches an `operation` to an **Observed Change** only when `customer_id` matches and concrete evidence agrees (e.g., matching `pipeline_execution_id` or `stack_id`). Nearby timestamps alone remain circumstantial; **Observed Changes** stays an independent record of what AWS reported.
- **Failure modes:**
  - Registry unreachable or token expired during CLI run: CLI queues the report in the local outbox (once implemented) or logs a dim one-line warning and exits with the local operation's real status.

### 10. Job Catalog and Migration Order

Classification: **R** = Read-only, **M** = Mutating, **D** = Destructive (terminal-only, never a worker job).

| Action / Job type | Class | Needs local files | Needs interactive input | Server-requestable? | Migration phase |
|---|---|---|---|---|---|
| Browse customers, active generation status, observed changes | R | No | No | Existing registry | Already live |
| Browser UI actions (theme, nav, copy, recents) | R / Browser M | No | Browser only | No (browser) | Already live |
| Workspace `init` / `import` / `open` | R / M | Yes (new/existing dir) | Yes (paths, profile) | No (local setup) | Stays local |
| `uninstall.reset` (delete local progress file) | D (local) | Yes (`.lza/`) | Confirmation | No (local maintenance) | Stays local |
| `config.init` (initial scaffold) | M / D (`--force`) | Yes (local dir) | Template choice | No (local setup) | Stays local |
| `status.publish` ("publish status now") | R | Optional (explicit target) | No | Yes | **Phase 0 (First slice)** |
| `pipeline.snapshot` / `pipeline.diagnostics` | R | No (explicit target + exec ID) | No | Yes | **Phase 1** |
| `status.overview` / `status.installer` / `status.config` | R | Yes (workspace + Git) | No | Yes | **Phase 2** |
| `installer.plan` | R | Yes (template + config) | No | Yes | **Phase 2** |
| `config.pull.prepare` / `config.push.prepare` | R | Yes (config dir + Git) | No | Yes | **Phase 2** |
| `uninstall.plan` (with complete-scope reporting & digest) | R | Optional (`global-config.yaml`) | Scope options | Yes | **Phase 2** |
| `installer.settings.save` / `installer.settings.reset` | M | Yes (`lza-workspace.yaml`) | Form values / confirm | Yes | **Phase 3** |
| `config.pull.apply` / `config.push.apply` | M | Yes (config dir + Git) | Conditional confirm | Yes | **Phase 3** |
| `config.deploy` (push + pipeline start) | M | Yes (config dir + Git) | Conditional confirm | Yes | **Phase 3** |
| `pipeline.start` (standalone / recovery) | M | Optional | Override if active | Yes | **Phase 3** |
| `installer.import` | M | Yes (`lza-workspace.yaml`) | Confirm | Yes | **Phase 4** |
| `installer.deploy` *(open question on `ROLLBACK_COMPLETE` replacement)* | M (D on `ROLLBACK_COMPLETE`) | Yes (template + config) | Plan + confirm | Yes (or terminal if D) | **Phase 4** |
| `lza uninstall --plan-digest <digest>` (after `uninstall.plan`) | D | Yes (workspace + progress) | Typed slug + findings override | **No (CLI terminal hand-off)** | **Phase 5** |

- **Phase 5 (Uninstall hand-off & generation closure):** The web UI runs `uninstall.plan` (Phase 2), displays the reviewed plan, `plan_digest`, and any `discovery_findings`, and prints `lza uninstall --plan-digest <digest>` for the engineer to run in their terminal. When the confirmed terminal uninstall completes and reports its outcome (or the administrator closes the generation manually), the server closes the customer's `ACTIVE` generation.

### 11. The First Slice: Framework + `status.publish`

- **Scope:** Minimal customer-centric job queue/lease/completion framework plus one read-only job type: `status.publish` ("publish status now"), alongside the registry contract migration to customer-centric URLs (Section 12).
- **Options:**
  1. **Build full log streaming, `job_plans`, outbox, and multi-step UI in slice 1.**
  2. **Build only `jobs` table + claim/heartbeat/complete endpoints + `lza worker run` + `status.publish` reusing `interfaces/agent/publication.py` + `"Publish status now"` button & polling in frontend.**
- **Recommendation & reason:** **Option 2.** It proves the end-to-end outbound worker loop, local `worker.yaml` `customer_id` mapping, `verify_customer_aws_context()` guard, lease expiry, and Risk 4 read-only reuse with minimal surface area.
- **Concrete components:**
  - **Backend (`backend/`):** `jobs` table (`id`, `customer_id`, `generation_id` nullable internal FK, `job_type`, `job_class`, `status`, `idempotency_key` unique on `(customer_id, idempotency_key)`, `lease_token`, `lease_expires_at`, `worker_id`, `worker_label`, `error_code`, `error_summary`, `result_summary`, `created_at`, `claimed_at`, `completed_at`); endpoints `POST /api/v1/customers/{customer_id}/jobs`, `GET /api/v1/customers/{customer_id}/jobs`, `GET /api/v1/jobs/{job_id}`, `POST /api/v1/worker/jobs/claim`, `POST /api/v1/worker/jobs/{job_id}/heartbeat`, `POST /api/v1/worker/jobs/{job_id}/complete`; background/request-time lease-expiry check transitioning expired jobs to `interrupted`.
  - **Workbench (`workbench/`):** `interfaces/worker/` (`lza worker bind`, `lza worker run`), `~/.config/lza-workbench/worker.yaml` (`0600`, mapping `customer_id -> workspace_dir`), default `allowed_job_types: ["status.publish"]`, `status.publish` handler reusing the existing explicit-target `interfaces/agent/publication.py` path (passing `persist_observations=False` to `get_root_status_workflow`) after `verify_customer_aws_context()`, then reporting job completion.
  - **Frontend (`frontend/`):** Regenerated API types (`npm run generate:api`), `"Publish status now"` button on the customer detail view, live polling of `GET /api/v1/jobs/{job_id}` until terminal state, refreshing the customer view on `succeeded`.
- **Acceptance criteria (checkable by eye against the running system):**
  1. **Happy path:** Click `"Publish status now"` with `lza worker run` active -> job transitions `queued -> claimed -> running -> succeeded`, customer `observed_at` updates, and new snapshot appears.
  2. **Deferred worker:** Click `"Publish status now"` with worker stopped -> job stays `queued` in UI; start `lza worker run` -> worker claims and completes it.
  3. **Account/region mismatch:** Configure local AWS profile to a different account or region -> job fails with `AWS_CONTEXT_MISMATCH`, UI shows sanitized error, and no snapshot is published.
  4. **Worker crash / lease expiry:** Kill `lza worker run` mid-job -> after 60s lease TTL, server shows job `interrupted`.
  5. **Disallowed job type:** Enqueue any job type other than `status.publish` -> worker does not claim/execute it (or rejects with `JOB_TYPE_NOT_ALLOWED`).
  6. **Zero incidental local writes (Risk 4):** Compare mtime/contents of `.lza/state.json` and `AWSAccelerator-InstallerStack.template` before and after `status.publish` -> unchanged.

### 12. Registry Contract Migration

Moving from user-facing `installation_id` to customer-centric internal generations requires a coordinated contract migration before or alongside the first worker slice:

- **Snapshot endpoint & generation lifecycle:**
  - Replace `POST /api/v1/installations/{installation_id}/snapshots` with `POST /api/v1/customers/{customer_id}/snapshots` (and move customer-facing read/change endpoints to `/api/v1/customers/{customer_id}/...`).
  - Customer registration (`POST /api/v1/customers`) accepts `expected_management_account_id`, `expected_home_region`, and `expected_installer_stack_name`, and automatically opens the customer's first `ACTIVE` internal generation copying those expectations.
  - On snapshot intake:
    - If an `ACTIVE` generation exists and `stack_id` matches (or is newly bound), accept the snapshot (`201`).
    - If an `ACTIVE` generation exists and a different `stack_id` arrives, return `409 Conflict` instructing the user to close the active generation first.
    - If no `ACTIVE` generation exists and a snapshot arrives with a new observed `stack_id`, automatically open a new `ACTIVE` generation under `customer_id` and accept the snapshot (`201`).
    - An `ABSENT` installer stack is recorded as observation evidence and shown in the UI; it never closes a generation automatically. A generation closes only on confirmed uninstall report or explicit administrator close (`POST /api/v1/customers/{customer_id}/generations/active/close` or equivalent).
- **Wire schema v2 (`schema_version = 2`):**
  - Bump `schema_version` from `1` to `2` in both `workbench/src/lza_workbench/status/publication.py` (`PublicationSnapshot`) and `backend/src/lza_registry/snapshot_schema.py` (`SnapshotIntake`).
  - Remove `installation_id` from the snapshot payload (and from `SnapshotAccepted` if not needed externally).
  - Update `backend/tests/test_snapshot_contract.py` to validate v2 serialization and intake agreement.
- **Workspace configuration (`lza-workspace.yaml`):**
  - Remove `installation_id` from `RegistryLink` (`workbench/src/lza_workbench/workspace/schema.py`); `registry` keeps only `url` and `customer_id`.
- **Existing development database migration:**
  - Add an Alembic migration in `backend/migrations/versions/` that:
    1. Copies `expected_management_account_id`, `expected_home_region`, and `expected_installer_stack_name` from the customer's latest installation onto `customer` (validating no conflicting values across a customer's existing rows).
    2. Retains `installation` as the internal generation table with server-generated IDs (`uuid`/`gen_id`), adds a partial unique index `uq_installation_one_active_per_customer` on `(customer_id)` where `status = 'ACTIVE'`, and keeps existing `snapshot` rows attached to their generation `id`.
- **`docs/registry-contract.md` updates:**
  - Document `POST /api/v1/customers/{customer_id}/snapshots`, `schema_version = 2`, the removal of `installation_id` from the wire payload and `lza-workspace.yaml`, and the generation-lifecycle `409 Conflict` rules.

---

## (a) Decisions (Accepted, Replaced, and Open)

1. **Worker local mapping source — Accepted:** Explicit `~/.config/lza-workbench/worker.yaml` (mode `0600`, managed by `lza worker bind`) mapping `customer_id -> workspace_dir` and optional AWS profile/role overrides.
2. **Destructive operations (replaced):** Destructive operations (deleting customer resources; currently only uninstall) are **not** worker jobs. The web UI runs read-only `uninstall.plan` and hands the engineer `lza uninstall --plan-digest <digest>` for terminal execution.
   - *Open question for owner:* Whether `installer.deploy` replacing a stack from `ROLLBACK_COMPLETE` should be terminal-only or a worker job remains open before Phase 4.
3. **Direct CLI operation reporting — Accepted (deferred past first slice):** Optional, best-effort, non-blocking `POST /api/v1/customers/{customer_id}/operations` when `registry` link + token are configured (`--no-report` opt-out), paired with the later one-way local outbox.
4. **Concurrent mutating job behavior — Accepted:** Reject a second mutating job for the same customer with `409 Conflict` rather than queueing it behind the active mutation.
5. **Job log retention — Accepted:** Prune `job_logs` after 30 days while keeping structured `jobs`/`job_steps`/`job_plans` metadata for 180–365 days.
6. **`.lza/state.json` write behavior on status reads — Accepted (narrowed):** Keep `.lza/state.json` as the local cache, offline status source, and uninstall resume journal, and keep current CLI and Local GUI defaults (`persist_observations: bool = True`). Agent and worker paths pass `persist_observations=False`; the first slice reuses `interfaces/agent/publication.py`, which already collects by explicit target without local writes.

---

## (b) Draft `ROADMAP.md` and `TODO.md` Updates

### Draft `ROADMAP.md` text (unresolved parts after first slice)

```markdown
## Unified Web Interface and Local Job Execution

The first slice establishes customer-centric registry generations (contract v2), outbound worker
polling, per-customer local binding, and the read-only `status.publish` job. Remaining work
requires incremental design confirmation before becoming implementation tasks in `TODO.md`:

- **Multi-user authentication and per-worker tokens:** Replace the single administrator bearer token
  with user authentication (OIDC/SSO) for the central frontend and per-worker scoped credentials bound
  to `(worker_id, owner_user_id)`.
- **Log streaming and retention:** Add chunked, redacted job log streaming (`job_logs`) with 30-day
  retention and bounded per-job size limits.
- **Plan-bound confirmation and locking:** Implement `job_plans` with Workbench-computed
  `plan_digest` verification, per-customer exclusive mutating locks, and multi-step `job_steps`
  tracking before enabling mutating jobs.
- **Capability migration:** Migrate non-destructive actions in risk order: pure AWS pipeline reads,
  local-bound status and plans (including `uninstall.plan` with complete-scope discovery),
  configuration and installer mutations, and installer deployment (after deciding `ROLLBACK_COMPLETE`
  replacement handling). Destructive uninstall execution stays in the engineer's terminal via
  `lza uninstall --plan-digest <digest>`.
- **One-way local outbox and direct CLI reporting:** Add a local outbox for unsent snapshots and
  best-effort CLI operation reporting (including confirmed uninstall completion to close the active
  generation) so standalone CLI runs correlate with Observed Changes without requiring connectivity.
```

### Draft `TODO.md` "Planned work" list (first slice only)

```markdown
## Local Job Execution (First Slice)

Planned work:

- [ ] Migrate the registry contract to customer-centric internal generations (`schema_version = 2`,
  `POST /api/v1/customers/{customer_id}/snapshots`, remove `installation_id` from `RegistryLink` and
  snapshot payloads, migrate existing DB rows, and update `docs/registry-contract.md`).
- [ ] Add `persist_observations: bool = True` to `get_root_status_workflow` (keeping CLI and Local
  GUI defaults) and pass `persist_observations=False` on agent and worker paths.
- [ ] Add `jobs` persistence and customer-centric API endpoints in `backend/` for enqueuing, listing,
  claiming with a 60s lease, heartbeating, completing, and expiring stale jobs to `interrupted`.
- [ ] Add `worker.yaml` (`0600`) local mapping (`customer_id -> workspace_dir` and optional AWS
  profile/role override) and `lza worker bind` / `lza worker run` in `workbench/`.
- [ ] Implement `status.publish` in the worker: verify `expected_management_account_id` and
  `expected_home_region` via `verify_customer_aws_context`, reuse `interfaces/agent/publication.py`
  to collect and publish a read-only snapshot, and report completion.
- [ ] Regenerate `frontend/` API types (`npm run generate:api`) and add a `"Publish status now"`
  action with live job-state polling on the customer detail view.
```

---

## (c) Required `PROJECT.md` Changes When the Worker Ships

When the worker ships, update `PROJECT.md` (scoped to durable architectural boundaries per its Architectural Change Rule):

- **Workspace & Customer Generation Model:** Clarify that `lza-workspace.yaml` links to a customer (`registry.customer_id`), that a customer has at most one `ACTIVE` internal installation generation managed by the registry, and that `.lza/state.json` remains the local cache, offline status source, and uninstall resume journal with one-way data flow to the server.
- **Purpose & Overview:** Note that Workbench provides a CLI, a local worker (`interfaces.worker`) for executing centrally requested read-only and non-destructive mutating jobs over outbound HTTPS, and the Local GUI until retired; destructive operations (currently uninstall) remain terminal-only CLI executions.
- **Package Responsibilities:** Add `interfaces.worker` alongside `interfaces.agent` as an outbound interface that reuses feature-owned actions, enforces local `customer_id` binding and `verify_customer_aws_context()`, and keeps local paths and AWS credentials off the central server.
- **Central Service Scope:** Clarify that the central service stores customer and generation metadata, published snapshots, and job coordination/audit records (`jobs`), while never holding AWS credentials, computing plan digests, or executing AWS operations.
