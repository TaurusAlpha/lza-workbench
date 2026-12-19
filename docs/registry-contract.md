# Registry snapshot contract

## Current contract

The public API identity is `customer_id`. The unique onboarding match key is the AWS management
account ID. Both publication paths accept `schema_version: 2` and `customer_id`. Generation assignment
is resolved at intake. Workbench verifies account and region before collecting.

- Direct CLI publication posts to `/api/v1/customers/{customer_id}/snapshots` with the administrator
  bearer. It requires HTTPS except on loopback. `--dry-run` prints JSON locally.
- A worker posts to `/api/v1/worker/jobs/{job_id}/snapshot` over HTTPS with its worker bearer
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

Observed Changes are derived from snapshots at read time and never cross generation boundaries.
The generation route and registry-wide `/api/v1/changes` feed are paginated newest first; feed
filters include customer, generation, severity, and receipt-time `since`. Existing change
classification, settled-state handling, actor attribution, and receipt-time presentation remain
unchanged. Changes are detected only when a snapshot is published, so freshness is bounded by the
last accepted CLI or worker publication.

## Greenfield development policy

Backward compatibility with earlier application versions, database schemas, snapshot formats,
workspace metadata, or API contracts is not required unless the project owner requests it.
Alembic remains the schema-management mechanism. The initial registry and worker revisions define
the unique management account and worker access policy for fresh installations. Phase 0.2 has no
upgrade or backfill for databases created from earlier revisions.
Existing development databases may be recreated by the owner when needed. This implementation
does not reset or modify any existing database.

## Workbench, frontend and onboarding

The Workbench workspace link contains only the registry URL and `customer_id`. The publisher
projects the v2 snapshot and posts to `POST /api/v1/customers/{customer_id}/snapshots`. The frontend
uses customer IDs for navigation, shows active generation status on customer detail, and retains
generation-specific snapshot and Observed Changes history. Customer registration and generation
closure use the customer-centric API.

The [read-only worker](job-execution-design.md#11-the-first-slice-framework--statuspublish)
uses this same intake. A job records dispatch and completion independently. Lease loss after
intake cannot roll back a snapshot. The current backend accepts a worker's success report without
requiring a linked snapshot receipt.

Connected init uses `POST /api/v1/worker/onboard`. The Registry trusts the enrolled worker's local
AWS verification. For a known account, onboarding checks region, installer name, active stack ARN
and access blocks. Onboarding stops when that account has no active generation. Snapshot intake
retains the separate successor-generation behavior above. See the
[job execution design](job-execution-design.md#phase-02--aws-native-customer-onboarding).
