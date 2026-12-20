# Frontend Design — LZA Workbench

This document records agreed UX and UI decisions. Detailed screen design evolves incrementally. PROJECT.md remains the architectural source of truth; registry and job execution contracts remain in their respective design documents.

## Principles

- Customer-centric, desktop-first split-pane operator workspace (React, TypeScript, Mantine).
- Compact engineering interface with light and dark themes, readable status labels, and monospace identifiers, diffs and logs.
- Distinguish observed resource state, observation freshness, collection outcomes and observed changes. Never present cached values as live state.
- For failed observations, retain the last known value where available, visually mark it as stale, and show its age and collection outcome/error code. Distinguish confirmed absence from unknown state. Reserve resource failure indicators for confirmed failures; collection failures are a separate signal.
- Observed changes do not establish causality. Display unknown actors as `Actor unknown`.
- External configuration changes are normal. Workbench is not the sole management interface.
- Configuration is diff-only for file content; no embedded YAML editor. Local editing remains external.
- Pipeline diagnostics focus on the latest execution. Execution history is secondary.
- Keep Workbench jobs distinct from AWS pipeline executions. Plan validity, worker affinity, mutation gates and recovery follow the job execution design; no fixed plan TTL. Worker lease expiry is independent of plan validity.
- Uninstall remains terminal-only; a future UI may present a read-only plan and reviewed digest according to the implemented CLI contract.

## Navigation and layout

The shell provides Customers and Workers navigation and a theme switcher. Changes,
Jobs and an Administrator/API connection indicator can be added when their scopes are agreed.
Workers manages enrollment, availability and administrative access overrides. Connected init is
the normal route to customer registration and worker association.

The customer workspace contains a searchable, resizable and collapsible sidebar (default width approximately 300px) and a detail pane. Current root-hosted hashes are `/#/customers`, `/#/customers/{customer_id}` and `/#/workers`.
Increment 1.2 extends customer routes for tabs and preserves deep links and browser navigation.
Clean pathname routing remains a separate hosting decision.

| Customer tab | Purpose |
|---|---|
| Overview | Resource state, attention required, freshness and recent observed changes |
| Configuration | Revisions, diffs, validation, synchronization and deployment |
| Pipelines | Latest execution, stages and diagnostics; secondary Execution history action |
| Jobs | Workbench operations, steps, outcomes and available logs |
| History | Observed changes and installation generation history |
| Installer | Installation and updates; secondary priority |

Only expose functional destinations. Keep generation identifiers and lifecycle controls out of the
customer card. Use generation identifiers only for history or explicit historical context. Do not
introduce a separate customer slug.

## Increment 1 — Application Shell + Overview

### Application Shell

- Compact header, approximately 48–52px high.
- Customer sidebar: search by available customer identity and region; filters All, Failed, Stale, Unknown and No active installation. Filters may overlap. Unknown or unfetched resource evidence implies neither healthy nor failed. Do not introduce a generic Drift filter.
- Customer rows: identifier, configured/deployed version or explicit mismatch, snapshot age, primary resource or freshness signal, and existing seven-day observed-change count with a warning indicator when applicable.
- Keep confirmed resource failures separate from stale or unknown observations. A customer without an active installation is not necessarily a closed customer.
- Preserve username/password sign-in, cookie-based session recovery on reload, logout and existing customer selection, registration and generation management functionality.

### Overview

Increment 1.2 is planned. The current shell hosts the existing customer detail and history controls.

- Customer header: customer identity, installation availability, management account, home region and latest snapshot receipt time, where available.
- Resource summary: configured and deployed LZA versions, installer stack, installer pipeline and configuration pipeline. Show version mismatch without calling it configuration drift.
- Show per-resource observation age and outcome independently of snapshot receipt time. Missing data must not imply success or failure.
- Attention required: confirmed resource failures and visibility problems, clearly distinguished; link to relevant functional detail views where available.
- Recent observed changes: previous and current values, severity, observation time where available, and actor attribution. Keep full history outside Overview.
- Integrate the existing status.publish action and job polling where supported. A successful job is not itself proof of fresh resource observations. Preserve cached data during refresh and show pending, failed and unavailable states.

### Acceptance criteria

- Customer and tab selection are URL-addressable; browser navigation works.
- Sidebar can be resized and collapsed; light and dark themes remain usable.
- Overview handles fresh, stale, absent, unknown, failed and no-active-installation cases using existing API semantics.
- Existing registry workflows remain accessible; no regression in authentication, registration, generation closure, snapshot history or observed changes.
- No new backend endpoints, worker operations or data-model changes are required for shell and Overview work. Unsupported actions are not presented as functional.

## Increment 1.2 API constraints

[api.generated.ts](../frontend/src/api.generated.ts) supplies schema and operation types generated from OpenAPI. The generic fetch wrappers do not infer response types from URLs or decode schemas at runtime. Routes below are under `/api/v1` and use administrator Web sessions. See [api.py](../backend/src/lza_registry/api.py), [schemas.py](../backend/src/lza_registry/schemas.py), [snapshot_view.py](../backend/src/lza_registry/snapshot_view.py), [changes.py](../backend/src/lza_registry/changes.py), [jobs.py](../backend/src/lza_registry/jobs.py) and [workers.py](../backend/src/lza_registry/workers.py).

| UI element | Available data | Limit |
| --- | --- | --- |
| Identity, search, header and registration | GET /customers and GET /customers/{id} return CustomerResponse with ID, display name, expected management account, home region, installer stack name and created_at. POST /customers opens the first unbound generation. | List provides no active status, version, receipt or resource fields. Target account and region are registered expectations. |
| Active installation, row status and receipt | GET /customers/{id}/status gives active GenerationDetail with stack binding, last_received_at, snapshot stale and current_view. | For a known customer, 404 `No active generation` means there is no active generation. Distinguish missing customer and read failure. An active generation may have no verified stack binding or snapshots. |
| Resources, mismatch, attention | current_view provides configured/deployed versions, installer stack, installer pipeline, configuration pipeline and repository. ObservedValue has value, last_observed_value, latest_outcome, observed_at, age_seconds and stale. | No latest-attempt timestamp or error code in ObservedValue. No dedicated attention summary or pipeline diagnostics. The newest raw payload by receipt may differ from latest comparable evidence or latest resource attempt. |
| Changes preview and counts | GET /changes accepts customer, generation, severity, receipt-time since, limit and offset. Returns items and total, with before/after, severity, receipt, nullable observed time and actor unknown. | Existing global seven-day sample is capped at 200 items. Per-customer counts from that sample are lower bounds, including 0+, when truncated. Warning presence is known only for sampled items. |
| Generation management and history | GET /customers/{id}/generations and its /{generation_id} detail, /changes and /snapshots. POST /customers/{id}/generations/{generation_id}/close takes a reason. | History is scoped to a generation; closure retains it. ABSENT never closes a generation. |
| Publication and worker availability | GET/POST /customers/{id}/jobs, GET /jobs/{job_id}, GET /workers?customer_id=… give enqueue, job states/errors and worker assignment/presence/readiness. | Only status.publish is enqueueable. A queueable request may lack an online eligible worker. No registry-wide job feed or full job logs UI. |

Snapshot receipt age, resource evidence age, collection outcome and job status require independent labels. GenerationDetail.stale is receipt-based (server default 24 hours, configurable). ObservedValue.stale reflects retained historical evidence with a non-observed latest outcome. Old observed values can have stale=false. Confirmed ABSENT can have a null current value with historical evidence, while versions can retain historical installer-derived values. Missing evidence is unknown. A new receipt or successful job can coexist with stale or absent resources. See [Registry Contract v2](registry-contract.md#current-state-history-and-changes) and [status.publish design](job-execution-design.md#11-the-first-slice-framework--statuspublish).

Show initial loading, no customers, no matches, no active generation, no snapshots and no changes distinctly. Keep same-customer cached results during refetch and enqueue, with a separate retryable error for failed reads. Distinguish unavailable counts and unresolved row status from zero or healthy. Keep job pending/failure, polling errors and worker availability separate. A 401 returns to sign-in.

## Increment 1.2 open decisions

- **Status read cost and coverage.** Every customer status request projects that generation's snapshot history. Bounded concurrency and loading visible rows first limit demand, but filtered results over unresolved customers are incomplete. Approve a visibly partial filter or budget a full-fleet scan before promising exhaustive results. Avoid refetching every cached row on every tick.
- **Classification.** Agree explicit stack and pipeline failure states and handling of last-known failures. Define whether the Stale filter covers old receipts, stale resource evidence or either. No per-resource age threshold or latest collection error code is present in the current projection; use returned outcome and age. Warning events and collection failures have separate meanings.
- **Navigation.** Hash navigation shipped in Increment 1.1. A clean-path hosting fallback remains a separate deployment decision. Retain Workers through a functional administrative entry point even if excluded from primary navigation. Decide whether existing Changes data warrants a global destination now. Customer job lists support a later customer Jobs tab without a registry-wide jobs feed.
- **Lifecycle freshness.** Invalidate active status on closure and publication. Keep normal reads independent of job polling because intake can commit before completion or lease loss. Do not let a cached historical generation substitute for active status.
- **Verification.** Follow the open [acceptance checks](phase-0-acceptance.md) for browser navigation, deployed serving, keyboard resize, dark-theme contrast and end-to-end workflow acceptance.

## Later increments

1. Jobs and History: integrate existing capabilities into the new workspace.
2. Pipelines: prioritize the latest execution, dynamic stages and diagnostics. Keep execution history behind a secondary action. Link to a specific configuration revision or file only when the backend provides reliable correlation; otherwise offer generic configuration navigation without implying causality.
3. Configuration: show local, remote and last successfully deployed revisions where available; display file contents only as diffs. Distinguish refresh, pull, push, validation and deployment. Do not silently overwrite local changes. A last successful deployment does not prove current AWS state.
4. Deployment: reviewed plans, confirmation, execution and recovery according to the job execution design. Explain blocked actions visibly.
5. Installer: installation and updates.

## Out of scope for Increment 1

- SSO, user management and Web password management. Phase 0.3 supplies the administrator session independently of the frontend redesign.
- YAML editor, full Git client or configuration mutation UI.
- New job execution capabilities, pipeline diagnostic APIs or worker management APIs.
- Speculative abstractions, new dependencies without a demonstrated need, and placeholder screens.
