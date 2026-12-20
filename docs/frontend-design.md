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

Increment 1.1 ships functional Customers and Workers navigation and a theme switcher. Changes,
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

Only expose functional destinations. Keep generation identifiers internal except where needed for history or explicit historical context. Do not introduce a separate customer slug.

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
- No new backend endpoints, worker operations or data-model changes are required. Unsupported actions are not presented as functional.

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
