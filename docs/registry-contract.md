# Registry snapshot contract

## Current contract

The public API identity is `customer_id`. The unique onboarding match key is the AWS management
account ID. Both publication paths accept `schema_version: 2` and `customer_id`. Generation assignment
is resolved at intake. Workbench verifies account and region before collecting.

- The administrator snapshot API at `/api/v1/customers/{customer_id}/snapshots` requires a Web
  session and CSRF header. It remains available for controlled intake such as synthetic demo
  data. Workbench publication uses the job endpoint.
- A worker posts to `/api/v1/worker/jobs/{job_id}/snapshot` with its worker bearer
  and the `X-Worker-Lease` header. The server checks a running job, lease ownership and the
  worker's current customer access.

| HTTP response | Meaning |
| --- | --- |
| `201 Created` | The backend committed a snapshot and returned its `received_at` timestamp. |
| `401 Unauthorized` | The bearer required by the selected intake path is missing or invalid. |
| `403 Forbidden` | The worker lacks access to the job or customer. |
| `404 Not Found` | The customer in the URL does not exist. |
| `409 Conflict` | Customer or target identity differs, the observation is stale or ambiguous, or the stack belongs to another or closed generation. |
| `422 Unprocessable Entity` | Request validation failed, including an unsupported schema version or unknown snapshot fields. |

Workbench treats any 2xx as success and also recognizes 403 as access denied. It reports 5xx
and transport failures as registry unavailability.

## Ownership and versioning

- The independent publisher model is `PublicationSnapshot` in
  [Workbench publication](../workbench/src/lza_workbench/status/publication.py).
- The backend intake model is `SnapshotIntake` in
  [backend snapshot schema](../backend/src/lza_registry/snapshot_schema.py).
- Workbench and backend keep independent models. Their focused tests validate the same v2 wire
  fields; the frontend API types are generated from backend OpenAPI.

The backend accepts only schema version 2. Versions are explicit so a future contract change can
be deliberate; obsolete snapshot versions and stored formats are not supported.

Workbench captures `collection_started_at` after AWS account and region verification and before
the first resource read. Snapshot intake uses the same validation on either path.

## Customer and generation lifecycle

Administrative registration opens an unbound `ACTIVE` generation. Connected onboarding of
an unknown account opens an active generation bound to the verified live installer ARN. Both
record the canonical account, region and installer name in the same transaction. Generation IDs are server-generated.
There is at most one active generation per customer, enforced by a PostgreSQL partial unique
index. Generations retain stack binding and lifecycle history; target expectations belong to the
customer.

Administrator closure targets a specific generation ID and records a reason. Retrying closure
cannot close a successor. `ABSENT` never closes a generation. A confirmed terminal uninstall
closure requires the generation's bound stack ID.

| Intake case | Result |
| --- | --- |
| Observed stack ID belongs to a closed generation | `409 CLOSED_GENERATION`; history remains attached to that generation. |
| Collection may have started before or during the latest closure | `409 STALE_GENERATION_OBSERVATION`; recollect after the boundary. |
| Active generation, matching observed ID | Append to that generation, `201`. |
| Unbound active generation, first eligible observed ID | Bind and append atomically, `201`. If newer or equally timed comparable installer evidence exists, reject as stale. |
| Active generation, different observed ID | `409 STACK_ID_CONFLICT`. |
| Active generation, absent or failed collection | Append outcome evidence to the active generation, `201`, when attributable. Binding does not change. |
| No active generation, eligible observed ID new to customer history | Open, bind, and append atomically, `201`. |
| No active generation, absent or failed collection | `409 NO_ACTIVE_GENERATION`. |

The backend serializes intake and closure on the customer row, including when there is no active
generation to lock. Writers lock customer before generation. A unique-index violation rolls back
the complete request.

## Target and live evidence validation

The customer resolved from the URL or the worker job must match the body customer ID.
Account, region and installer stack name must match the registered target. An `OBSERVED` installer stack requires a stack ID whose ARN matches
that account, region, and name, plus a timestamped live observation. Non-observed outcomes do not
provide lifecycle identity.

Current live evidence can bind or open a generation. Connected onboarding can also bind an initial
generation or an existing unbound active generation from a trusted worker's locally verified
installer ARN. Publishers must not synthesize a fresh timestamp
for cached observations.

## Timestamp and clock-skew policy

V2 timestamps must be offset-aware and are compared as UTC instants. The backend allows at most
five minutes of positive clock skew: `collection_started_at` and resource timestamps may not be
more than five minutes ahead of registry time; resource evidence may not predate
`collection_started_at` by more than five minutes. Collection start must be more than five minutes
after the latest generation closure before it can be attributed to a successor. This deliberately
creates a five-minute ambiguity window after closure.

For `OBSERVED` and `ABSENT`, `observed_at` orders comparable evidence. Other attempted outcomes
require `last_attempt_at` to advance visibility ordering. `NOT_COLLECTED` without a timestamp does
not advance the outcome baseline. For ties, the first accepted entry wins. Server `received_at`
is tracked separately and never determines observation ordering.

## Current state, history, and changes

Snapshots are append-only and scoped to a generation. History returns the original v2 payload and
receipt time. Current values are selected per resource: comparable evidence is ordered by
`observed_at`, and latest collection outcome by `last_attempt_at` (falling back to `observed_at`
for `OBSERVED`/`ABSENT`). A newer `ABSENT` reports no current value while retaining the last
observed value as history. A newer failed attempt updates visibility and keeps the last comparable
value stale. Older evidence can be stored but cannot regress current state or change baselines.

Observed Changes are derived at read time from append-only snapshots. Keep a separate comparable
baseline per resource and generation. Compare only `OBSERVED` and `ABSENT`.
`ACCESS_DENIED`, `AUTH_UNAVAILABLE`, `COLLECTION_FAILED` and `NOT_COLLECTED` are visibility
gaps. They do not change the baseline or produce a change. Ignore intermediate stack statuses
ending in `_IN_PROGRESS` and pipeline statuses `InProgress` and `Stopping`.

The generation route and registry-wide `/api/v1/changes` feed paginate newest first by the
newer snapshot's receipt time. The registry-wide feed accepts customer and generation filters,
severity and receipt-time `since`. Each item carries generation ID, field, category, severity,
previous and current values, snapshot references, receipt time, observation time if available,
and actor. Detection is bounded by the last accepted snapshot. Scheduled publication is a
separate decision.

### Observed Changes rules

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
  actor is currently unknown.
- Later, reported local operation outcomes (CLI, Web, or worker) can be related to an observed
  change when both refer to the same installation and there is supporting evidence, such as a
  matching pipeline execution ID. The operation report explains what Workbench attempted; the
  observed change remains a separate fact about what AWS reported. A nearby operation alone does
  not establish who caused a change.

## Greenfield development policy

Backward compatibility with earlier application versions, database schemas, snapshot formats,
workspace metadata, or API contracts is not required unless the project owner requests it.
Alembic remains the schema-management mechanism. The consolidated initial revision defines
the unique management account and worker access policy for fresh installations. There is no upgrade or backfill for databases created from earlier revisions.
Normal startup preserves data. Only an explicit, authorized development reset recreates the database.

## Workbench, frontend and onboarding

The Workbench workspace link contains only the registry URL and `customer_id`. The publisher
projects and posts the v2 snapshot through the worker job endpoint. The frontend
uses customer IDs for navigation, shows active generation status on customer detail, and retains
generation-specific snapshot and Observed Changes history. Customer registration and generation
closure use the customer-centric API.

The [read-only worker](job-execution-design.md#11-the-first-slice-framework--statuspublish)
uses this same intake. A job records dispatch and completion independently. Lease loss after
intake cannot roll back a snapshot. Successful completion requires a snapshot receipt associated with that specific job.

Connected init uses `POST /api/v1/worker/onboard`. The Registry trusts the enrolled worker's local
AWS verification. For a known account, onboarding checks region, installer name, active stack ARN
and access blocks. With no active generation, onboarding can open a successor using the same closure timing and
installer evidence rules as snapshot intake. See the
[job execution design](job-execution-design.md#aws-native-customer-onboarding).
