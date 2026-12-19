# Frontend Implementation Review

> Historical review before the Increment 1.1 shell. Customer and Workers hash routes, the
> searchable/resizable/collapsible sidebar and theme switching now exist. Customer tabs and
> the active Overview remain pending. See the [current frontend design](frontend-design.md)
> and [acceptance runbook](phase-0-acceptance.md).

## 1. Executive Summary

Increment 1 can reuse the registry's React application, in-memory administrator session, generation status and history, and publication workflow. Add a persistent customer workspace and make Overview read active-generation evidence independently of historical selection. Existing APIs suffice, subject to a decision on the cost and completeness of fleet-wide status reads. The current Workers screen also needs a preserved entry point.

## 2. Current Frontend Architecture

- [index.html](../frontend/index.html) loads [main.tsx](../frontend/src/main.tsx), which mounts Registry with React createRoot under MantineProvider. The theme uses teal, medium radius and an Inter/system font stack with forced light mode. [registry.css](../frontend/src/registry.css) supplies fixed colors, a 65px-minimum masthead and full-width dashboard views. Mantine supplies controls, tables, badges and drawers.
- [package.json](../frontend/package.json) declares React/React DOM ^19.2.0, Mantine Core/Hooks ^8.3.0 and TanStack Query ^5.90.0. Tooling includes TypeScript ~5.9.0, Vite ^7.2.0, Vite React plugin ^5.1.0, openapi-typescript ^7.10.0, ESLint ^9.39.0 and Vitest ^4.0.0. These are declared ranges. The [registry guide](../backend/README.md#develop-the-customer-list) specifies Node.js 22.
- [Registry](../frontend/src/Registry.tsx#L162) switches among list, customer detail and Workers using React state. Selection is a customer object, Workers is a boolean, and Back is a callback. There is no router or URL-based selection. [Vite](../frontend/vite.config.ts) proxies API, OpenAPI and registry guide requests on loopback. Production [main.py](../backend/src/lza_registry/main.py) serves the SPA at root and assets at /assets, with a docs redirect when the index is absent and no clean-path SPA fallback.
- React owns forms, selections and drawers. TanStack Query owns server state, with a fresh query client per token submission. List and detail each independently refetch active queries every 60 seconds, disable retries and focus refresh on their registry reads, and use abort signals. Worker presence polls every five seconds and pending publication jobs every three.

## 3. Existing Component Inventory

| Component | Verified behavior |
| --- | --- |
| [CustomerList](../frontend/src/Registry.tsx#L47), [CustomerTable](../frontend/src/CustomerTable.tsx#L137) | List sorted by display name then ID. Identity, region and account are shown. Customer ID and seven-day change count open detail. Registration drawer submits existing target metadata, invalidates customers and opens the new customer. No row status reads or search/filter controls. |
| [CustomerDetail](../frontend/src/CustomerDetail.tsx#L89) | Target metadata, assigned workers, generation selector, resource values and receipt time. Defaults to active generation or last returned generation when no active one exists. A valid historical selection persists. Both history queries start on generation selection. Drawers show paginated changes (50 per page) and raw snapshots. Active-generation closure requires a reason, targets the specific generation and invalidates the generation list. |
| [Observation and Versions](../frontend/src/CustomerTable.tsx#L23) | Display value and outcome with age only in the stale branch. Version comparison normalizes a leading release/ and labels mismatch. The same module's ObservedChangesList shows previous/current values, severity, receipt time, optional observation time and context, and Actor unknown. |
| [SignIn](../frontend/src/Registry.tsx#L19), [registryApi.ts](../frontend/src/registryApi.ts) | Token entered into a password field and held in memory. Relative fetches send bearer auth, omit cookies and reject redirects. Protected reads validate the token. 401 resets the session and cache boundary and shows rejection. Other errors use a string server detail when available, with token redaction. No API address picker or explicit connection status. |
| [PublishStatus](../frontend/src/CustomerDetail.tsx#L32) | Reads job list, prefers an existing pending job, polls detail while queued/claimed/running, and shows status and error fields. Enqueue seeds cache, disables duplicate clicks while pending and reuses the request key after enqueue failure. Success invalidates generations, detail, changes, snapshots and global counts. |
| [Workers and CustomerWorkers](../frontend/src/Workers.tsx) | Working enrollment, assignment/removal, revocation and re-enrollment. Customer panel shows assigned workers, online state and reported eligible bindings. Offline or unbound workers can leave publication queued. |

## 4. API and Data Availability

[api.generated.ts](../frontend/src/api.generated.ts) supplies schema and operation types generated from OpenAPI. The generic fetch wrappers do not infer response types from URLs or decode schemas at runtime. Routes below are under /api/v1 and use the administrator bearer. See [api.py](../backend/src/lza_registry/api.py), [schemas.py](../backend/src/lza_registry/schemas.py), [snapshot_view.py](../backend/src/lza_registry/snapshot_view.py), [changes.py](../backend/src/lza_registry/changes.py), [jobs.py](../backend/src/lza_registry/jobs.py) and [workers.py](../backend/src/lza_registry/workers.py).

| UI element | Available data | Limit |
| --- | --- | --- |
| Identity, search, header and registration | GET /customers and GET /customers/{id} return CustomerResponse with ID, display name, expected management account, home region, installer stack name and created_at. POST /customers opens the first unbound generation. | List provides no active status, version, receipt or resource fields. Target account and region are registered expectations. |
| Active installation, row status and receipt | GET /customers/{id}/status gives active GenerationDetail with stack binding, last_received_at, snapshot stale and current_view. | For a known customer, 404 “No active generation” means no active generation. Distinguish missing customer and read failure. An active generation may have no verified stack binding or snapshots. |
| Resources, mismatch, attention | current_view provides configured/deployed versions, installer stack, installer pipeline, configuration pipeline and repository. ObservedValue has value, last_observed_value, latest_outcome, observed_at, age_seconds and stale. | No latest-attempt timestamp or error code in ObservedValue. No dedicated attention summary or pipeline diagnostics. The newest raw payload by receipt may differ from latest comparable evidence or latest resource attempt. |
| Changes preview and counts | GET /changes accepts customer, generation, severity, receipt-time since, limit and offset. Returns items and total, with before/after, severity, receipt, nullable observed time and actor unknown. | Existing global seven-day sample is capped at 200 items. Per-customer counts from that sample are lower bounds, including 0+, when truncated. Warning presence is known only for sampled items. |
| Generation management and history | GET /customers/{id}/generations and its /{generation_id} detail, /changes and /snapshots. POST /customers/{id}/generations/{generation_id}/close takes a reason. | History is scoped to a generation; closure retains it. ABSENT never closes a generation. |
| Publication and worker availability | GET/POST /customers/{id}/jobs, GET /jobs/{job_id}, GET /workers?customer_id=… give enqueue, job states/errors and worker assignment/presence/readiness. | Only status.publish is enqueueable. A queueable request may lack an online eligible worker. No registry-wide job feed or full job logs UI. |

Snapshot receipt age, resource evidence age, collection outcome and job status require independent labels. GenerationDetail.stale is receipt-based (server default 24 hours, configurable). ObservedValue.stale reflects retained historical evidence with a non-observed latest outcome. Old observed values can have stale=false. Confirmed ABSENT can have a null current value with historical evidence, while versions can retain historical installer-derived values. Missing evidence is unknown. A new receipt or successful job can coexist with stale or absent resources. See [Registry Contract v2](docs/registry-contract.md#current-state-history-and-changes) and [status.publish design](docs/job-execution-design.md#11-the-first-slice-framework--statuspublish).

Show initial loading, no customers, no matches, no active generation, no snapshots and no changes distinctly. Keep same-customer cached results during refetch and enqueue, with a separate retryable error for failed reads. Distinguish unavailable counts and unresolved row status from zero or healthy. Keep job pending/failure, polling errors and worker availability separate. A 401 returns to sign-in.

## 5. Increment 1 Gap Analysis

| Design requirement | Current support | Evidence | Required change |
| --- | --- | --- | --- |
| Compact header, product name, Customers, functional global destinations and admin/API state | Partially supported | Registry masthead has Customers, Workers and guide | Compact header and connection slot based on protected reads. Existing global Changes feed can support a destination; no global Jobs feed. Preserve Workers access. |
| Searchable, resizable and collapsible ~300px sidebar | Unsupported | CustomerTable occupies a separate full-width view | Persistent sidebar with bounded resize, keyboard controls and search by name, ID and region. |
| All, Failed, Stale, No active installation filters | Unsupported | No filters or row status query | Derive from resolved active status. Align definitions and disclose incomplete coverage. |
| Customer row identity, versions/mismatch, snapshot age, primary signal and seven-day warning count | Partially supported | CustomerTable has identity/count; Versions is detail-only | Reuse count and version logic. Add bounded status reads and label unavailable states. |
| URL-addressable customer/tab and browser navigation | Unsupported | Registry local selection with callback Back | Use root-hosted hash URLs with real links and browser history. |
| Light and dark themes | Unsupported | main.tsx forces light; registry.css hardcodes colors | Enable Mantine color scheme and update custom surfaces and status styles. |
| Header identity, installation availability, account, region and latest receipt | Partially supported | CustomerDetail mixes target and selected-generation receipt | Compose from CustomerResponse and active status; distinguish no active generation, unbound and unknown. |
| Resource summary, version mismatch and independent evidence age/outcome | Partially supported | Detail displays resources; Observation shows age only when stale | Use labelled resource cards, retain last-known evidence, distinguish confirmed absence from unknown and show available age. |
| Attention and functional detail links | Unsupported | Detail shows raw statuses/outcomes without an attention summary | Derive separate failure and visibility groups from active evidence. Link to existing relevant history where useful. |
| Recent changes with values, severity, times and actor | Partially supported | ObservedChangesList renders fields inside history drawer | Add bounded customer-filtered preview using that renderer; keep full history separate. |
| Worker refresh/polling, cached data and unavailable states | Partially supported | Working PublishStatus and CustomerWorkers on detail | Reuse in Overview, add invalidations for new queries and expose polling errors without clearing evidence. |
| Auth, registration, closure, snapshot and change history preserved | Supported | Existing session, forms and generation drawers | Keep entry points and lifecycle scoping. Reuse history controls in functional History. |
| Existing contracts and functional destinations only | Supported | Existing operations cover Increment 1's core. Configuration, Pipelines and Installer detail destinations are absent | Defer future tabs. Resolve Jobs/Changes navigation scope and preserve the existing worker workflow. |

## 6. Proposed Component and File Changes

Use /#/customers/{customer_id}/overview and /#/customers/{customer_id}/history with a small hash parser, hash-change listener and anchors. Retain the requested URL through sign-in and 401 handling, resolve the customer after authentication and show a clear invalid destination state. Reset customer-scoped form, drawer and historical-selection state when customer ID changes. Clean pathname URLs require a hosting fallback and a separate deployment decision.

| File | Current responsibility | Proposed action | Reason |
| --- | --- | --- | --- |
| [frontend/src/main.tsx](../frontend/src/main.tsx) | Bootstrap and theme | Enable Mantine color scheme | Use existing provider. |
| [frontend/src/Registry.tsx](../frontend/src/Registry.tsx) | Session, header, list, registration and navigation | Preserve session and registration; add shell, routes and one authenticated refresh timer | Persistent sidebar and no duplicate active-query timers. |
| [frontend/src/CustomerTable.tsx](../frontend/src/CustomerTable.tsx) | Wide list, count, observation and change presentation | Adapt list to sidebar; preserve count semantics and reuse change renderer | Fit compact rows and keep history access. |
| [frontend/src/CustomerDetail.tsx](../frontend/src/CustomerDetail.tsx) | Generation detail, history, closure and publication | Compose customer workspace, reuse history on its own route and publication on Overview; load drawer data on demand | Scope current view to active evidence and retain historical workflows. |
| frontend/src/CustomerOverview.tsx (new) | — | Compose active status, attention and bounded changes | Keep selected-generation history independent. Share status query keys with sidebar. |
| frontend/src/ResourceObservation.tsx (new if consumed across list and detail) | — | Move and extend Observation and Versions together | Share labelled display of values, age and outcome. Apply one small status derivation for badges, filters and attention. |
| [frontend/src/Workers.tsx](../frontend/src/Workers.tsx) | Administration and customer availability | Preserve and reuse | Existing management and refresh context. |
| [frontend/src/registry.css](../frontend/src/registry.css) | Layout and fixed light colors | Update shell, focus/resize treatment and scheme-aware colors | Light/dark usability across workspace and forms. |
| [frontend/src/registryApi.ts](../frontend/src/registryApi.ts), [frontend/src/api.generated.ts](../frontend/src/api.generated.ts), Vite and backend serving | Transport, contract types and hosting | Preserve contracts and hosting; expose HTTP error status in the client only if needed for precise no-active handling | Reuse current endpoints and root hosting. |

## 7. Implementation Sequence

1. Introduce URL selection around the existing views. Verify deep links through sign-in, back/forward, invalid IDs, post-registration selection and continued Workers access.
2. Add shell geometry, compact sidebar, local search and theme controls. Consolidate the one-minute registry refresh while preserving worker/job polling.
3. Add active-status queries and shared observation rendering. Verify missing, absent, stale and failed evidence independently. Enable fleet filters after settling status coverage.
4. Compose active Overview and functional History with existing controls. Add a bounded customer changes preview. Keep the selected historical generation out of Overview queries.
5. Move publication controls into Overview and extend invalidation to active status and recent changes. Perform manual browser acceptance in both themes, including closure, queued offline work, publication failure, stale cached values and auth expiry during polling.

## 8. Risks, Blockers, and Open Decisions

- **Status read cost and coverage.** Every customer status request projects that generation's snapshot history. Bounded concurrency and loading visible rows first limit demand, but filtered results over unresolved customers are incomplete. Approve a visibly partial filter or budget a full-fleet scan before promising exhaustive results. Avoid refetching every cached row on every tick.
- **Classification.** Agree explicit stack and pipeline failure states and handling of last-known failures. Define whether the Stale filter covers old receipts, stale resource evidence or either. No per-resource age threshold or latest collection error code is present in the current projection; use returned outcome and age. Warning events and collection failures have separate meanings.
- **Navigation.** Hash navigation shipped in Increment 1.1. A clean-path hosting fallback remains a separate deployment decision. Retain Workers through a functional administrative entry point even if excluded from primary navigation. Decide whether existing Changes data warrants a global destination now. Customer job lists support a later customer Jobs tab without a registry-wide jobs feed.
- **Lifecycle freshness.** Invalidate active status on closure and publication. Keep normal reads independent of job polling because intake can commit before completion or lease loss. Do not let a cached historical generation substitute for active status.
- **Verification.** Source review only. Browser navigation, deployed serving, keyboard resize, dark-theme contrast and end-to-end workflow acceptance remain unverified.
