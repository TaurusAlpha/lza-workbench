# Local Job Execution Design

This document defines the planned architecture for requesting LZA operations from the central
frontend (`frontend/`) and executing them on an engineer's machine via a local Workbench worker
(`lza worker`). Phase 0 implements customer-centric dispatch and execution of `status.publish`.
Other jobs, steps, plans, progress messages, log streaming and scoped credentials remain future work.

- **Customer-centric model:** A customer has at most one `ACTIVE` LZA installation (an internal generation with a server-generated ID that is never typed by users). `lza-workspace.yaml`, the UI, and the API paths address `customer_id`. Target expectations (`expected_management_account_id`, `expected_home_region`, `expected_installer_stack_name`) belong to the customer; a different account or region means a different customer.
- **Generation lifecycle:** Registration opens the first generation. Explicit administrator
  action closes the reviewed generation. Eligible live evidence of a new stack opens a successor
  when no active generation exists. Confirmed terminal uninstall reporting is a later closure path.
  See the [current Registry Contract v2](registry-contract.md#current-contract) for conflicts and
  observation ordering.
- **Credentials & local mapping:** The central server (`backend/` +
  PostgreSQL) keeps the customer registry and job metadata. It does not hold AWS credentials
  or execute AWS operations. The local Workbench worker polls over outbound HTTPS and executes
  using the engineer's local AWS profile. The mapping
  `customer_id -> local workspace + AWS profile` remains on the engineer's machine and is never
  sent to the server.
- **Destructive operations & interfaces:** The planned central UI offers read-only uninstall
  preview and a terminal hand-off. The CLI remains usable without the server. The Local GUI
  remains during migration and the first worker slice uses a single administrator.

---

## Step 0: Verification of the Five Inventory Risks

### 1. One active workspace shared across Local GUI requests — **Confirmed**

- **Evidence:**
  - `workbench/src/lza_workbench/interfaces/web/app.py:41-45, 66-67`: `create_app()` instantiates a single `ActiveWorkspaceContext` shared across both status and uninstall routers.
  - `workbench/src/lza_workbench/interfaces/web/context.py:13-25`: `ActiveWorkspaceContext` holds mutable process-wide `workspace_dir`, `prepared_import`, and `_cache` without locking or request scoping.
  - `workbench/src/lza_workbench/interfaces/web/status.py:141-153, 187, 226, 231-235`: `POST /api/workspace/open`, `POST /api/workspace/init/apply`, and `POST /api/workspace/import/apply` mutate `context.workspace_dir` globally; `POST /api/workspace/import/prepare` overwrites `context.prepared_import`. All status, installer, configuration, and pipeline routes read `context.require_workspace_dir()`.
  - `workbench/src/lza_workbench/interfaces/web/uninstall.py:142-143, 327-330, 371, 418`: `_active_uninstall_lock` and `_is_uninstall_running` are module-level globals; `GET /api/uninstall/progress` and `POST /api/uninstall/reset` read whichever workspace is currently active in `ActiveWorkspaceContext`, even if an uninstall thread is running for another workspace.
- **CLI comparison:** **Local GUI only.** Each CLI invocation is scoped to `Path.cwd()` or explicit `target_dir`/`workspace_dir`.

### 2. Configuration overwrite consent and preview binding

The historical unconditional consent is fixed in the [Local GUI](../workbench/src/lza_workbench/interfaces/web/static/js/configuration.js#L496).
Configuration apply still reassesses without binding consent to the reviewed inputs
([pull](../workbench/src/lza_workbench/configuration/pull.py#L137), [push](../workbench/src/lza_workbench/configuration/push.py#L125)).

### 3. Uninstall discovery, reviewed scope, and resume

The historical findings were hidden discovery failures, unreviewed changes to the deletion set,
and name-only resume keys. Current source implements [structured discovery findings](../workbench/src/lza_workbench/workspace/uninstall/inventory.py#L478),
digest and incomplete-discovery checks ([Local GUI](../workbench/src/lza_workbench/interfaces/web/uninstall.py#L147),
[CLI](../workbench/src/lza_workbench/interfaces/cli/uninstall.py#L392)),
and [composite account/region/name resume keys](../workbench/src/lza_workbench/workspace/uninstall/executor.py#L175)
for new records. Legacy progress without composite keys still uses name-only matching. The Local
GUI still has an apply route and process-wide running flag. Terminal-only execution is the migration
policy. The central preview and terminal hand-off are future work.

Local GUI apply rejects explicitly selected bucket names or retained-resource IDs outside the
re-derived inventory when deletion of that resource type is enabled. It reports the unknown
items before digest comparison or executor launch.
[Selection validation](../workbench/src/lza_workbench/interfaces/web/uninstall.py#L164)

The uninstall digest covers account IDs, regions, stack identities, enabled and selected bucket
and retained-resource identities, the accelerator prefix, and the delete/skip flags. Canonical
sets are sorted and deduplicated. Discovery findings, the incomplete-discovery override, and
volatile metadata such as stack creation time are outside the digest. A findings-only change
leaves the digest valid. Apply separately blocks on current findings unless the override is
explicitly supplied. If findings clear, that guard permits apply.
[Digest inputs](../workbench/src/lza_workbench/workspace/uninstall/models.py#L207) ·
[Discovery guard](../workbench/src/lza_workbench/interfaces/web/uninstall.py#L211)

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
  - Display job outcomes separately from observed AWS resource and pipeline status. Never
    display `interrupted` as a pipeline status. A pipeline may continue after lease loss.
  - Step states (`job_steps`): `pending`, `running`, `succeeded`, `failed`, `skipped`.
  - Step fields: `step_name`, `step_order`, `status`, `started_at`, `finished_at`, `output_summary`, `error_code`, `error_message`.
- **Idempotency & retry:**
  - Enqueue accepts client `idempotency_key` enforced via unique index on `(customer_id, idempotency_key)`.
  - Read-only jobs retry by creating a new job (`retry_of_job_id`).
  - Mutating jobs **never** implicitly repeat completed steps. A `partially_completed` `config.deploy` allows an explicit follow-up `pipeline.start` only after Section 4 recovery checks; an interrupted mutation requires reconciliation before a fresh plan can be reviewed and a new apply authorized.
- **Failure modes:**
  - Worker crashes mid-step: lease expires, job becomes `interrupted`, an unconfirmed step stays unresolved and holds the mutation gate.
  - Duplicate click in frontend: `idempotency_key` returns the existing job instead of enqueuing a second mutation.

### 2. Worker Protocol

- **Options:**
  1. **Outbound HTTPS short-polling with lease + heartbeat:** Worker polls `POST /api/v1/worker/jobs/claim` (3–5s jittered interval when idle), renews via `heartbeat`, streams logs, and posts completion.
  2. **Outbound HTTPS long-polling (25–30s held connections).**
  3. **Outbound WebSockets.**
- **Recommendation & reason:** **Option 1 (HTTPS short-polling with lease + heartbeat).** It matches the existing `httpx2` outbound HTTPS pattern in `interfaces/agent/publication.py`, works behind corporate proxies/NAT without stateful connection management in FastAPI/Uvicorn, and keeps latency under 5 seconds for interactive operations.
- **Protocol details:**
  - **Claim & lease:** `POST /api/v1/worker/jobs/claim` sends `protocol_version`, `workbench_version`, `local_customer_ids[]`, `publish_customer_ids[]` and `supported_job_types`. Server atomically claims the oldest eligible `queued` job (`FOR UPDATE SKIP LOCKED`) and returns `job_id`, `lease_token`, `lease_expires_at` (60s TTL), and job payload.
  - **Heartbeat & progress:** `POST /api/v1/worker/jobs/{job_id}/heartbeat` every 20s with `lease_token` and optional `step_name`, `progress_current`, `progress_total`, `message`.
  - **Log streaming:** Append-only `POST /api/v1/worker/jobs/{job_id}/logs` with `lease_token`, `seq` (monotonic int), `stream` (`stdout`/`stderr`/`event`), `chunk` (max 32 KiB/request, 1 MiB/job cap), `timestamp`. Worker redacts secrets/paths before upload; server scrubs again on intake.
  - **Completion:** `POST /api/v1/worker/jobs/{job_id}/complete` with `lease_token`, terminal `status`, `steps[]`, `result_summary`, `plan_record` (for plan jobs), `error_code`, `error_summary`. Idempotent on `(job_id, lease_token)`.
  - **Crash detection:** Server sweeper marks `claimed`/`running` jobs with `lease_expires_at < now()` as `interrupted` and rejects late heartbeats/completions with `409 Conflict` (`LEASE_EXPIRED`). Read-only jobs need no recovery gate. Mutation recovery follows Section 4.
  - **Identity & auth:** Phase 0.1 derives worker identity from an individual revocable bearer.
    The initial shared administrator worker credential has been superseded.
  - **Version compatibility:** Claim includes `protocol_version: 1` and
    `supported_job_types: {job_type: schema_version}`. The server skips jobs without a matching
    schema and intersects locally available capabilities with administrative assignments.
- **Failure modes:**
  - Network blip > 60s during long CloudFormation run: lease expires and server marks `interrupted`; the worker stops initiating side effects when it can no longer establish a valid lease. An AWS request already submitted can continue after lease expiry.
  - Oversized log flood from CodeBuild diagnostics: worker truncates at 1 MiB/job and marks `logs_truncated=true`.

### 3. Confirmation Model

- **Options:**
  1. **Boolean `overwrite_confirmed` flag on apply** (current Local GUI pattern).
  2. **Server-stored `job_plans` record with Workbench-computed `plan_digest` and reviewed target and revisions for non-destructive mutating jobs, and terminal-only CLI hand-off (`--plan-digest`) for destructive operations.**
  3. **Worker execution of destructive jobs with interactive terminal acceptance.**
- **Recommendation & reason:** **Option 2.** Non-destructive mutating jobs get safe web review bound to a Workbench-computed digest, while destructive operations (deleting customer resources, including uninstall) stay out of the worker entirely and require direct engineer execution in the terminal.
- **Contract:**
  - **Digest ownership:** `plan_digest` is defined and computed **only** by Workbench (`workspace/uninstall/models.py` and feature plan modules). The server stores and displays `plan_digest` and **never** computes it.
  - **Plan validity:** External changes are routine because Workbench does not exclusively control
    LZA. Plans have no fixed TTL. Immediately before mutation, under the operation lock, the
    worker or terminal CLI verifies the reviewed target identity and operation-specific revisions
    (such as local content hashes and remote object versions), re-derives the plan and digest,
    and checks live preconditions. Block execution if required checks fail or cannot be verified.
    Worker execution also requires a valid lease. Renewal does not validate a plan and lease
    expiry does not invalidate one.
  - **Non-destructive mutating worker jobs:** A `*.plan` / `*.prepare` job persists a `job_plans` row: `plan_id`, `customer_id`, `job_type`, `plan_digest`, `plan_summary`, reviewed target identity and operation-specific revisions. Enqueueing `*.apply` requires `plan_id` and `plan_digest`. Server records `confirmed_by`, `confirmed_at`, and rejects mismatched plans (`409`/`422`). If `recomputed_digest != plan_digest`, the worker aborts with `PLAN_DRIFT` and marks the job `failed`.
  - **Destructive operations (including uninstall):** Execution stays in the terminal. The planned central UI runs the read-only `uninstall.plan` job, displays the reviewed plan, `plan_digest`, and any discovery findings, and hands the engineer `lza uninstall --plan-digest <digest>`. The CLI re-derives the plan locally, aborts if the hashed scope changes, separately checks current discovery findings, and requires terminal confirmation. Outcome reporting follows in Phase 5.
  - **Workspace affinity:** A workspace-dependent plan eligible for apply records the authenticated planning worker
    and opaque local binding ID/revision alongside its customer, generation when relevant,
    operation and digest. Only that worker with that binding may claim the apply. A workspace
    reassignment or replacement, or a change to the effective target or AWS profile/role mapping,
    invalidates the binding revision. The worker checks the local binding and re-derives the digest
    under the operation lock before any side effect. Missing, changed or unavailable binding
    requires a new plan and confirmation, including after worker replacement. Paths and AWS
    settings stay local. A workspace-independent plan can use any eligible worker with the same
    verified target, authorized operation and matching digest. Phase 2 previews made before scoped
    worker credentials are available can be reviewed but require a new authenticated plan for apply.
  - **Installer replacement:** The `ROLLBACK_COMPLETE` replacement branch deletes a stack.
    Route it to the terminal, including when revalidation first discovers the replacement.
  - **Actor separation:** Web user confirms (`confirmed_by` in `job_plans` / `jobs`); worker owner executes non-destructive jobs (`executed_by_worker_id`), and the engineer executes destructive operations directly in their terminal.
- **How this closes Risks 2 and 3:**
  - **Risk 2:** The `config.pull.prepare` / `config.push.prepare` plan hashes `requires_confirmation` and `confirmation_reason`. If no warning existed at preview, `overwrite_confirmed` is `false`. If a local edit or remote change introduces a conflict before apply, `recomputed_digest` differs and the worker aborts with `PLAN_DRIFT`.
  - **Risk 3:** `uninstall.plan` surfaces structured `discovery_findings` when any account/region/API fails and computes `plan_digest` over the exact `(account_id, region, stack_name, stack_id)`, `s3_bucket`, and `(account_id, region, resource_type, physical_id)` deletion set. Because `uninstall.apply` does not exist on the worker, the server can never execute a rebuilt deletion set; the engineer runs `lza uninstall --plan-digest <digest>` in their terminal, which re-derives locally, aborts on drift, blocks on incomplete discovery unless `--allow-incomplete-discovery` is explicitly passed, and keys resume by `(account_id, region, stack_name)`.
- **Failure modes:**
  - An unchanged Git revision cannot establish that the target stack still permits deployment.
  - A background change to hashed inputs between review and execution requires a new plan and confirmation.

### 4. Mutation concurrency and recovery

**Central coordination.** Use a durable exclusive mutation gate per customer. Enqueue acquires it
atomically. Acquire execution permission and record the potential side effect under the same
server-side lease check used by expiry, so expiry can distinguish a claim that never obtained
permission from an ambiguous dispatch. A conflicting request gets `409 Conflict` with the blocking
job ID. Persist available correlation information before dispatch and add returned identifiers as
they become available. Release the gate after a known safe result or verified cancellation before execution. If a running job
expires, disconnects or otherwise ends with an ambiguous side effect, mark it `interrupted` and
keep the gate in recovery. A cancellation or a late completion cannot release it. Read-only jobs
can expire, retry as new jobs and run during recovery.

**Observation refresh.** After failed, interrupted or partially completed mutations, refresh
affected local and AWS observations. If the executor is unavailable, arrange a separate read
by an eligible worker or engineer. Report unavailable observations as such. Refresh alone
cannot resolve uncertain steps or clear the central gate or local recovery marker.

**Reconciliation.** An eligible worker or engineer checks authoritative systems for the recorded
side effects and establishes that the old executor can no longer initiate writes. Use the actual
CloudFormation stack/operation, pipeline execution ID, S3 version or Git ref where available.
Account for requests with lost responses, effects from completed steps and any still-running
external operation. Record the evidence, resolved step outcomes, and the administrator's resolution.
Release the gate only after the external operation is terminal or verified never to have started,
and the affected remote and local state is understood well enough to proceed. Keep unknown,
inaccessible or in-progress results blocked. A fresh plan is useful after reconciliation and
cannot establish these facts by itself. A follow-up may start a missing pipeline step only when
the prior push and non-start have been established. Keep unresolved records until recovery finishes.

**Local coordination.** Before Phase 3, CLI, Local GUI and worker entry points must share a
cross-process exclusive operation lock keyed by the canonical local workspace. Hold it from
precondition and binding checks through side effects and durable result recording. Acquire it
before taking any state-file lock. `state_file_lock` protects short state-file updates, while the
operation lock covers workflows that change YAML, templates, Git or remote resources. Include
terminal uninstall and any still-exposed conflicting Local GUI mutation. Pure reads can run
concurrently where they do not depend on a consistent workspace view. Incidental writes must
coordinate with the mutation or be disabled. Persist an in-flight recovery marker before side
effects. A released OS lock after a crash leaves the marker in place pending local reconciliation.
Report recovery evidence through a path separate from lease completion.

The CLI checks the local lock and recovery record without contacting the server. Central gates
coordinate server-dispatched mutations. Separate workspaces or machines running standalone
commands against the same target require engineer coordination and feature-specific remote
preconditions. The read-only first slice requires neither mutation gate nor operation lock.

### 5. Local Mapping and Identity

- **Options:**
  1. **Auto-scan a root directory for `lza-workspace.yaml` files on worker startup.**
  2. **Explicit local mapping file `~/.config/lza-workbench/worker.yaml` (mode `0600`) managed via `lza worker bind`.**
  3. **Store workspace paths on the central server.** (Rejected by settled constraints.)
- **Recommendation & reason:** **Option 2 (`~/.config/lza-workbench/worker.yaml`, mode `0600`).** Multiple workspaces on disk can link to the same `customer_id`; explicit binding avoids ambiguous directory scans and keeps local paths and AWS profiles strictly off the server (matching `registry-token` permissions in `workspace/registry_credentials.py`).
- **Mapping & verification:**
  - `worker.yaml` stores `worker_id`, scoped `credential`, `registry_url`, `default_allowed_job_types[]`, and `customers: {customer_id: {workspace_dir, aws_profile?, role_arn?, allowed_job_types?}}`.
  - Before every AWS-touching job, the worker loads `lza-workspace.yaml`, checks `registry.customer_id == job.customer_id`, checks `aws.account_id == job.expected_management_account_id` and `aws.region == job.expected_home_region`, resolves `AwsExecutionContext`, and calls `verify_customer_aws_context()` (`workspace/target_verification.py`).
  - **Server job payload allowlist:** `job_id`, `customer_id`, `generation_id` (server-internal active generation, optional), `job_type`, `job_schema_version`, `job_class`, `expected_management_account_id`, `expected_home_region`, `expected_installer_stack_name`, `plan_id`, `plan_digest`, `parameters` (allowlisted domain fields only). **Never** AWS profiles, role ARNs, credentials, tokens, or local filesystem paths.
- **Failure modes:**
  - Unbound `customer_id`: worker only claims `customer_ids` present in `worker.yaml`, so unmapped customers stay `queued` until a bound worker polls (or surface "no eligible worker online").
  - Wrong AWS SSO session active locally: `verify_customer_aws_context()` fails immediately before any AWS read/write; job fails with `AWS_CONTEXT_MISMATCH`.

### 6. Trust boundary and operation authorization

The worker trusts its configured central server over HTTPS to authenticate the administrator,
authorize and record the request and its confirmation, and dispatch the authorized job. Within a
locally enabled scope, a compromised server can request an allowed operation and fabricate
confirmation metadata. A Workbench-computed digest proves that re-derived plan inputs and effects
match the reviewed plan record. The digest provides no proof of who reviewed or authorized it.

The worker defaults to `status.publish`. It checks the configured registry origin, locally enabled
customer and operation, payload schema, binding when applicable, and local target against the
request. AWS-backed actions verify the effective account and region and check relevant resource
identity. The worker accepts only typed feature inputs and refuses arbitrary commands, paths,
credentials, role overrides from payloads, and destructive execution. The engineer explicitly
enables permitted mutating capabilities locally. Credentials and mappings use restricted local files.

Phase 0.1 issues revocable credentials scoped to worker identity, assigned customers, and
`status.publish`. Worker job operations verify identity, current customer authorization and
lease ownership. Snapshot intake uses a running publication job and the same target validation
as direct publication. Direct CLI publication and administrator actions use the administrator bearer.
Later mutation phases must define authorization for each additional operation and its confirmation.

### 7. Observation Versus Persistence

- Keep current CLI and Local GUI status defaults. The agent and first worker reuse the existing
  explicit-target publication path (`workspace_dir=None`), which skips state-file writes. Add a
  persistence switch with a later workspace-bound status job if needed. The central server never
  writes local state. A one-way local outbox remains later work.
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
- **Recommendation & reason:** **Option 2 (best-effort, non-blocking reporting with `--no-report` opt-out, deferred past the first slice).** It enables correlating **Observed Changes** with CLI actions—and lets a confirmed `lza uninstall --plan-digest <digest>` close the specific generation it removed—without ever blocking offline or air-gapped CLI usage.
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
| `status.publish` ("publish status now") | R | Workspace metadata only | No | Yes | **Phase 0 (First slice)** |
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
| `installer.deploy` | M (D on `ROLLBACK_COMPLETE`) | Yes (template + config) | Plan + confirm | Yes for non-destructive paths | **Phase 4** |
| `lza uninstall --plan-digest <digest>` (after `uninstall.plan`) | D | Yes (workspace + progress) | Interactive confirmation + findings override if needed | **No (CLI terminal hand-off)** | **Phase 5** |

- **Phase 5 (Uninstall hand-off & generation closure):** The planned central UI runs `uninstall.plan` (Phase 2), displays the reviewed plan, `plan_digest`, and any `discovery_findings`, and offers `lza uninstall --plan-digest <digest>` with the equivalent CLI scope/options for the engineer to run in their terminal. An uninstall report must identify the bound stack and match the active generation at close time. Delayed reports for prior generations leave the current generation intact. Explicit administrator close is available with Registry Contract v2.

### 11. The First Slice: Framework + `status.publish`

Phase 0 is implemented. See [worker setup](../workbench/README.md#local-worker).
Routes below use the `/api/v1` prefix. Customer and job reads and job enqueue use the
administrator bearer. Worker job routes use the enrolled worker bearer.

| Method and path | Behavior |
| --- | --- |
| `POST /customers/{customer_id}/jobs` | Send `{"job_type":"status.publish","idempotency_key":"unique-request-id"}`. Reusing the key returns the same job for this customer. Use a new key for a new attempt. |
| `GET /customers/{customer_id}/jobs` | List jobs newest first. |
| `GET /jobs/{job_id}` | Read current status and server-generated summaries. |
| `POST /worker/jobs/claim` | Protocol 1, schema 1. Return the oldest eligible unlocked job with its target and lease token, or JSON `null`. |
| `POST /worker/jobs/{job_id}/heartbeat` | Send `lease_token` immediately to enter `running`, every 20 seconds during work and before snapshot upload. Each renewal grants 60 seconds. |
| `POST /worker/jobs/{job_id}/snapshot` | Send a v2 snapshot with the `X-Worker-Lease` header for the running job. |
| `POST /worker/jobs/{job_id}/complete` | Send `lease_token` and `status` of `succeeded` or `failed`. Failures require `error_code` of `INVALID_BINDING`, `AWS_CONTEXT_MISMATCH` or `PUBLICATION_FAILED`. Replaying an identical completion returns the original result. |

Lease ownership uses the token, stored as a hash. Invalid transitions and expired or wrong
leases return 409. Queue reads, enqueue and claim sweep expired jobs. Heartbeat and completion
check expiry under the job row lock. Interrupted jobs require a new request. Polling job detail
every three seconds can skip brief intermediate states. Success means snapshot intake accepted
the payload. Individual resource outcomes still follow Registry Contract v2.


- **Scope:** Minimal customer-centric job queue/lease/completion framework plus one read-only job type: `status.publish` ("publish status now"), after the registry contract migration to customer-centric URLs (Section 12).
- **Options:**
  1. **Build full log streaming, `job_plans`, outbox, and multi-step UI in slice 1.**
  2. **Build only `jobs` table + claim/heartbeat/complete endpoints + `lza worker run` + `status.publish` reusing `interfaces/agent/publication.py` + `"Publish status now"` button & polling in frontend.**
- **Recommendation & reason:** **Option 2.** It proves the end-to-end outbound worker loop, local `worker.yaml` `customer_id` mapping, `verify_customer_aws_context()` guard, lease expiry, and Risk 4 read-only reuse with minimal surface area.
- **Concrete components:**
  - **Backend (`backend/`):** `jobs` table (`id`, `customer_id`, `generation_id` nullable internal FK, `job_type`, `job_class`, `status`, `idempotency_key` unique on `(customer_id, idempotency_key)`, `lease_token`, `lease_expires_at`, `worker_id`, `worker_label`, `error_code`, `error_summary`, `result_summary`, `created_at`, `claimed_at`, `completed_at`); endpoints `POST /api/v1/customers/{customer_id}/jobs`, `GET /api/v1/customers/{customer_id}/jobs`, `GET /api/v1/jobs/{job_id}`, `POST /api/v1/worker/jobs/claim`, `POST /api/v1/worker/jobs/{job_id}/heartbeat`, `POST /api/v1/worker/jobs/{job_id}/complete`; background/request-time lease-expiry check transitioning expired jobs to `interrupted`.
  - **Workbench (`workbench/`):** `interfaces/worker/` (`lza worker bind`, `lza worker run`), `~/.config/lza-workbench/worker.yaml` (`0600`, mapping `customer_id -> workspace_dir`), default `allowed_job_types: ["status.publish"]`, `status.publish` handler reusing the existing explicit-target `interfaces/agent/publication.py` path after `verify_customer_aws_context()`, then reporting job completion.
  - **Frontend (`frontend/`):** Regenerated API types (`npm run generate:api`), `"Publish status now"` button on the customer detail view, live polling of `GET /api/v1/jobs/{job_id}` until terminal state, refreshing the customer view on `succeeded`.
- **Acceptance criteria (checkable by eye against the running system):**
  1. **Happy path:** Click `"Publish status now"` with `lza worker run` active -> job transitions `queued -> claimed -> running -> succeeded`, customer `observed_at` updates, and new snapshot appears.
  2. **Deferred worker:** Click `"Publish status now"` with worker stopped -> job stays `queued` in UI; start `lza worker run` -> worker claims and completes it.
  3. **Account/region mismatch:** Select a profile in a different account or change the workspace home region -> job fails with `AWS_CONTEXT_MISMATCH`, UI shows sanitized error, and no snapshot is published.
  4. **Worker crash / lease expiry:** Force-stop the worker mid-job without graceful shutdown -> after 60s lease TTL, server shows job `interrupted`. If intake already committed, the snapshot remains valid independently of job completion.
  5. **Disallowed job type:** Enqueue any job type other than `status.publish` -> worker does not claim/execute it (or rejects with `JOB_TYPE_NOT_ALLOWED`).
  6. **Zero incidental local writes (Risk 4):** Compare mtime/contents of `.lza/state.json` and `AWSAccelerator-InstallerStack.template` before and after `status.publish` -> unchanged.

### 12. Registry Contract v2 Cutover

Registry Contract v2 is implemented across the backend, Workbench publisher and frontend. Its
customer-centric intake, lifecycle, history, and cutover behavior is defined in the
[current contract](registry-contract.md#current-contract). Registry v2 passed automated integration and manual acceptance.
The read-only worker reuses the CLI publication path.

### Phase 0.1 — Worker registration and management

Phase 0.1 precedes Phase 1 pipeline inspection. Administrators create worker registrations and
receive a 15-minute, single-use enrollment token. The local engineer redeems it through
`lza worker register --registry-url`. The registry stores hashes of both token types and returns
the individual worker credential once. The local secret stays in private `worker.yaml`.

| Method and path under `/api/v1` | Credential and purpose |
| --- | --- |
| `GET /workers` | Administrator. List workers and presence. Optional `customer_id` filters by assignment. |
| `POST /workers` | Administrator. Create registration and issue enrollment token. |
| `POST /workers/{worker_id}/enrollment` | Administrator. Replace a pending token or issue a token after revocation. |
| `POST /workers/{worker_id}/revoke` | Administrator. Invalidate credentials and interrupt leased jobs. |
| `PUT /workers/{worker_id}/customers/{customer_id}` | Administrator. Explicitly allow or restore customer access. |
| `DELETE /workers/{worker_id}/customers/{customer_id}` | Administrator. Persist an access block and interrupt that worker's leased jobs for the customer. |
| `POST /worker/enroll` | Single-use enrollment token. Receive worker identity and credential. |

Polling reports local customer IDs and those with a readable link and enabled publication. The
registry shows both assigned and locally ready customers. Presence is online for 60 seconds
after the last successful authenticated poll or job communication. Eligibility combines current
assignment, reported local readiness and supported schema. The worker verifies the target again
at execution time. Publication remains queueable while workers are offline or unbound.

Re-enrollment retains the worker ID and customer assignments and clears previous presence.
Revocation and assignment removal serialize with the worker's job API requests. Already accepted
snapshots remain valid. See the [operator workflow](../workbench/README.md#local-worker).
Phase 0.1 manual HTTPS and AWS acceptance remains open in TODO.md.

### Phase 0.2 — AWS-native customer onboarding

An engineer enrolls a worker once and authenticates externally. Connected `lza init` uses STS and
CloudFormation to verify the deployed installer in the chosen home region. It checks the Registry
target before staging the recoverable installer settings and downloading the current configuration.
The worker sends only account, region, installer name and stack ARN to
`POST /api/v1/worker/onboard`. A check-only request neither creates a customer nor grants access.
The backend trusts the authenticated worker's AWS assertion. It has no AWS credentials.

After download validation and local destination reservation, the worker finalizes onboarding. The
management account unique constraint and transactional insert make concurrent registrations converge
on one internal customer ID. The Registry checks the registered region, installer name and active
stack identity. It rejects closed or conflicting targets. New records use the management account
as the initial display name. Local aliases are independent.

Finalization grants `status.publish` access automatically. An administrator can block a worker and
customer pair with the existing customer access route. That decision persists across onboarding and
re-enrollment until an administrator explicitly restores access. Job claims still require a locally
ready binding. The workspace and registry are separate systems. If finalization succeeds and local
installation fails, retrying matches the same customer without making it ready prematurely.

Phase 0.2 precedes Phase 1 pipeline inspection. Live two-engineer acceptance remains open in TODO.md.


### Phase gates

| Phase | Requirements |
| --- | --- |
| 0 · Registry v2, then `status.publish` | Registry v2 accepted. Worker automated checks passed with isolated PostgreSQL and mocked AWS. Local worker confirmed by owner. |
| 0.1 · Worker registration | Enrollment, scoped credentials, presence and assignment implemented. Manual acceptance pending. |
| 0.2 · Customer onboarding | Read-only connected init, account matching and automatic worker access. Manual acceptance pending. |
| 1 · AWS reads | Explicit targets and execution IDs, credential failure reporting, bounded and redacted diagnostics. |
| 2 · Workspace reads and plans | Side-effect-free previews, opaque binding identity/revision on workspace-dependent plans, and structured discovery findings on uninstall previews. |
| 3 · First mutation | Authorized confirmation bound to a plan, apply affinity where required, central recovery gate, shared local operation lock and recovery marker, and durable step outcomes, live plan revalidation and post-mutation observation refresh. |
| 4 · Installer deployment | Operation-specific CloudFormation recovery and terminal hand-off for the stack deletion/replacement branch. |
| 5 · Uninstall hand-off and reporting | Reviewed scope and terminal execution, removal of GUI apply as the flow is replaced, and target-bound completion reporting if automatic closure is enabled. |

Optional outbox and CLI operation reporting, log streaming and retention, and SSO/multi-user
features remain later work.
