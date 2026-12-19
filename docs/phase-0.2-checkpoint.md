# Architecture checkpoint after Phase 0.2

Source checkpoint at `59c408f` with a clean worktree at entry. This records source inspection
and documentation changes. Runtime checks were outside the checkpoint scope.

## Baseline

| Boundary | Current behavior |
| --- | --- |
| Workbench | Standalone CLI and retained Local GUI own AWS authentication, execution, workspace files and recovery. Connected init is an explicit Registry-aware mode. It reads AWS and the configured repository, prepares a new local working copy and records a sync baseline. |
| Identity | One Registry customer per AWS management account. Internal customer IDs survive local name and profile differences. Region, installer name and active installer ARN constrain adoption. Separate engineers use independently enrolled workers and workspaces. |
| Authority | The Registry trusts identity and target assertions from valid enrolled workers. Successful connected init grants customer access unless explicitly blocked. Access restoration and credential re-enrollment are administrator actions. |
| Registry | Persists customer targets, generations, allowlisted snapshots, scoped worker identities, access, presence and job metadata. Configuration bodies, local paths and AWS credentials remain local. |
| Execution | Only `status.publish` is dispatchable. Eligibility intersects server access, enabled local bindings and supported schema. Publication uses a verified explicit target and a running lease. Presence and lease expiry are independent. |
| Frontend | Increment 1.1 supplies the split-pane shell, hash-based customer and Workers navigation, search, resizing, collapse and themes. Increment 1.2 customer tabs and active Overview are pending. |
| Mutations | Future dispatched mutations require reviewed operation-specific plans, live revalidation without a fixed plan TTL, valid leases, an exclusive central gate, a shared local operation lock, durable recovery evidence and observation refresh. Terminal-only destructive execution remains the policy. |

## Approved decisions implemented

Connected init and snapshot intake now share generation resolution. Publication jobs are
customer-scoped and require a job-specific receipt for success. Administrative creation, grant,
block, restore and revocation remain available. Increment 1.2 filters are approved and recorded
in the frontend design. The fresh Alembic schema was consolidated. Download/upload and the
duplicate executable alias were removed, and installer template/version discovery now shares a
feature helper. Frontend extraction and dependency cleanup remain deferred.

Automated verification passed with 70 backend tests on disposable PostgreSQL, 80 focused
Workbench tests and 10 frontend tests. TypeScript and the Workbench import architecture
contract passed. API types, both lockfiles and the file architecture were refreshed.
Live HTTPS, AWS and browser acceptance remain open.

## Decisions at the checkpoint (historical)

1. **Adopting a successor generation.** Worker onboarding rejects a known account with no active
   generation. V2 intake can open a successor after the closure boundary using a new observed
   installer ARN. Decide whether connected init should continue to require a separate lifecycle
   step or should apply the same evidence and timing rules itself. Preserve closed ARN and
   clock-skew protection either way. [Onboarding](../backend/src/lza_registry/onboarding.py) ·
   [Intake](../backend/src/lza_registry/intake.py)
2. **Job generation and receipt semantics.** Enqueue records an active generation ID. Execution
   and intake resolve customer scope independently of that field. Completion also accepts a
   success report without a recorded receipt. Decide whether a publication job is intentionally
   customer-scoped through a generation change or should be pinned. Separately decide whether
   success requires an intake receipt linked to the job. Keep resource freshness independent of
   job status. [Jobs](../backend/src/lza_registry/jobs.py) · [Job tests](../backend/tests/test_jobs.py)
3. **Administrative bootstrap and overrides.** Manual customer creation and proactive allow are
   still available. Confirm whether to keep them for recovery or seeding before removing the
   UI or API. Durable block and explicit restore remain required. Worker enrollment authorizes
   trust in the worker's account assertion. Any narrower admission policy needs a separate decision.
   [Registry API](../backend/src/lza_registry/api.py) · [Worker access](../backend/src/lza_registry/workers.py)
4. **Overview status coverage.** The design still needs a decision on how fleet filters represent
   customers whose resource status has not been fetched. Keep job outcome, receipt age and
   per-resource observation failure distinct. Preserve existing hash routes while extending them
   for tabs. [Frontend review](frontend-implementation-review.md)

Onboarding's two-system recovery is documented in [PROJECT.md](../PROJECT.md). A Registry
association without a completed local binding is possible after a failure. There is no implied
distributed transaction or remote workspace repair.

## Greenfield cleanup inventory at the checkpoint (historical)

| Priority | Location and evidence | Dependencies and risk | Recommended action |
| --- | --- | --- | --- |
| P0 | [jobs.py](../backend/src/lza_registry/jobs.py), [models.py](../backend/src/lza_registry/models.py), [test_jobs.py](../backend/tests/test_jobs.py). `Job.generation_id` is populated on enqueue but unused for dispatch and intake. Success tests complete without a snapshot. | Closure race semantics, snapshot history and UI job success. High risk of changing product behavior. | Resolve owner decision 2 first. Remove the unused FK if customer-scoped, or enforce the pin. Change success tests only after defining receipt semantics. Preserve lease replay and interruption tests. |
| P1 | [Registry.tsx](../frontend/src/Registry.tsx), [api.py](../backend/src/lza_registry/api.py), [workers.py](../backend/src/lza_registry/workers.py), [Workers.tsx](../frontend/src/Workers.tsx). Manual registration and proactive allow remain alongside connected init. Access handlers still carry assignment names even though DELETE now persists denial. | Admin drawer and post-registration links, fixture customer creation, manual binding/recovery, generated types. High risk if block or restore disappears. | Resolve owner decision 3. Remove only superseded bootstrap UI/API or narrow to documented recovery. Rename assignment identifiers where they obscure policy. Preserve durable deny/restore tests and use onboarding fixtures for standard adoption. |
| P1 | [Alembic revisions](../backend/migrations/versions). The initial customer, queue and worker revisions describe a fresh schema, and Phase 0.2 amended earlier revisions. None provides a data upgrade for existing databases. | Bootstrap in Compose, tests migrating to head and owner's existing volumes. High deployment risk. | Review schema after API decisions. Consider squashing into one fresh baseline if it simplifies bootstrap. Verify on disposable PostgreSQL. Keep owner approval separate for any data replacement. |
| P2 | [CLI command registrations](../workbench/src/lza_workbench/interfaces/cli/main.py), [packaging](../workbench/pyproject.toml), [import guidance](../workbench/src/lza_workbench/workspace/import_workspace.py). `config download/upload` alias `pull/push`; `lza-workbench` aliases `lza`. Import still suggests `config download`. | Docs, scripts and downstream invocations that may use aliases. Moderate user-facing risk. | Prefer canonical `pull/push` and `lza`. Review callers and change guidance before removing aliases. Treat installer/config status aliases as an operator-navigation choice. |
| P2 | [connected init](../workbench/src/lza_workbench/interfaces/worker/onboarding.py), [installer import](../workbench/src/lza_workbench/installer/import_deployed.py), [workspace import](../workbench/src/lza_workbench/workspace/import_workspace.py). All orchestrate live installer discovery, template/version reads and local sync using shared primitives, with different failure policies. | Connected init requires verified target and complete download. Local import supports partial AWS visibility and explicit repair. Moderate risk to standalone autonomy. | Consolidate only repeated discovery that can preserve each caller's error policy. Keep local repair and offline import. Retire any duplicate template retrieval only after tracing SSM fallback. |
| P2 | [CustomerTable.tsx](../frontend/src/CustomerTable.tsx), [CustomerDetail.tsx](../frontend/src/CustomerDetail.tsx). The old table shell is gone. The module still owns live observation, version and changes renderers. Customer detail retains generation selection and history drawers. | Sidebar counts, detail, history, rendering tests and planned Overview. Moderate risk to historical evidence. | Move or rename renderers when Overview/History establish ownership. Remove superseded screens only after replacement acceptance. Keep current polling and change-count behavior. |
| P3 | [frontend package manifest](../frontend/package.json). `@mantine/hooks` has no direct import in current frontend source. | Mantine dependency and peer resolution, npm lockfile and future shell/Overview use. Unverified removal candidate. | Check peer requirements and incremental work before deciding whether the direct entry is redundant. No other dead module or dependency is confirmed by this source pass. |

No legacy worker bearer or workspace-format migration was found on the current paths. Retain strict
current-format validation, independent v2 snapshot models, local metadata repair, timestamp
fallbacks for stale evidence and standalone CLI operation. These serve current boundaries.

## Original cleanup order and acceptance

1. Obtain owner decisions on generation, receipts and administrative escape hatches.
2. Update behavior and regression coverage together. Keep the block/restore boundary and existing
   installation history intact.
3. Simplify fresh schema bootstrap once the retained models are clear. Regenerate API types and
   file architecture after the later code changes.
4. Remove aliases and merge repeated local discovery in small changes. Coordinate UI cleanup with
   Increment 1.2.
5. Perform live two-engineer onboarding, worker lifecycle and light/dark shell acceptance using
   [the runbook](phase-0-acceptance.md). Record actual evidence before checking off [TODO.md](../TODO.md).
