# Registry snapshot contract

## Current v1

`lza registry publish` sends a JSON snapshot to
`POST /api/v1/installations/{installation_id}/snapshots`. Workbench checks the local AWS
account and region before collecting observations. It sends the registry administrator token as
an `Authorization: Bearer` credential. Workbench requires HTTPS for non-loopback registry URLs.
With `--dry-run`, it prints the JSON locally.

| HTTP response | Meaning |
| --- | --- |
| `201 Created` | The backend committed a new snapshot and returned its `received_at` timestamp. |
| `401 Unauthorized` | The administrator bearer token is missing or invalid. |
| `404 Not Found` | The installation in the URL does not exist. |
| `409 Conflict` | The installation is closed, the IDs or expected AWS target fields differ, or the reported stack ID differs from the bound stack ID. |
| `422 Unprocessable Entity` | Request validation failed, including an unsupported schema version or unknown snapshot fields. |

Workbench treats any 2xx as success and also recognizes 403 as access denied. It reports 5xx
and transport failures as registry unavailability.

## Versioning and ownership

Workbench sends `schema_version` as the integer `1`. The Backend accepts only that version
and rejects missing or unsupported versions with 422.

- Publisher model `PublicationSnapshot` lives in [Workbench publication](../workbench/src/lza_workbench/status/publication.py).
- Intake model `SnapshotIntake` lives in [Backend snapshot schema](../backend/src/lza_registry/snapshot_schema.py).
- The [contract test](../backend/tests/test_snapshot_contract.py) serializes the publisher model,
  validates it with the intake model, and checks that the JSON data agrees.

Keep both copies so both applications can validate independently. For a wire contract change,
bump `schema_version` and update both copies and the contract test together.


## Planned v2

The public identity is `customer_id`. Use `POST /api/v1/customers/{customer_id}/snapshots` and
customer-centric status and history routes. Workbench sends integer `schema_version: 2` and
`customer_id`, with no `installation_id` in the write payload or workspace registry link. Verify
the URL/body customer and registered account, region and installer stack name. On `OBSERVED`,
require a stack ID whose ARN matches that target and a timestamped live observation. Non-observed
outcomes provide no stack identity for lifecycle decisions. Keep the two contract models and their
agreement check. The coordinated cutover also updates the CLI publisher and frontend API types.

### Generation lifecycle and intake

Registration records the customer expectations and opens the first unbound `ACTIVE` generation in
one transaction. New generation IDs are server-generated. Generation expectations are copied
from the customer. Close requires an explicit administrator action in v2, targeting the reviewed
active generation so retries cannot close a successor. A later confirmed terminal uninstall report
must match the bound stack/generation. `ABSENT` alone never closes a generation.

| Intake case | Result |
| --- | --- |
| Observed stack ID belongs to any closed generation for this customer | `409 CLOSED_GENERATION`. Existing history stays attached to that generation. Recollect live if the publication is delayed. |
| Collection may have started before or during the latest generation closure | `409 STALE_GENERATION_OBSERVATION`. Recollect after closure. This covers delayed observations with no stack ID and collections spanning the transition. |
| Active generation, matching observed ID | Append to that generation, `201`. |
| Unbound active generation, first eligible observed ID | Bind and append atomically, `201`. If a strictly newer or equally timed comparable installer observation (`OBSERVED` or `ABSENT`) already exists, reject the stale binding and ask for a fresh collection. |
| Active generation, different observed ID | `409 STACK_ID_CONFLICT`. Verify the live stack and review the current generation before closing it. |
| Active generation, absent or failed collection | Append outcome evidence to the active generation, `201`, if attributable under the time boundary above. Its status and binding stay as they were. |
| No active generation, eligible observed ID new to this customer's history | Open, bind and append atomically, `201`. |
| No active generation, absent or failed collection | `409 NO_ACTIVE_GENERATION`. There is no generation to attach evidence to and the response tells the caller why. |

Require an offset-aware `collection_started_at` captured by Workbench before the first resource
read. Compare timestamps as UTC instants and validate v2 timestamps for ordering and plausible
clock skew. Require the start time to be later than the latest closure by more than the supported
positive clock skew before attributing the capture to a post-close generation. If the time or
scope is ambiguous, reject and ask for fresh collection after the boundary. For an automatically
opened successor, also reject identity-less collections that started before the collection that
opened it. Keep these boundaries separate from server `received_at`. Only live collection evidence
can open or bind a generation. A v2 publisher must never synthesize a fresh timestamp for cached
evidence.

Serialize intake and closure on the customer row, including when there is no active row to lock.
Within that transaction, re-read lifecycle state, validate scope and timing, open or bind if
eligible, and append the snapshot. A partial unique index on the customer with `status = 'ACTIVE'`
enforces the invariant. Any write path follows the same lock order. After simultaneous intake, a
second request with the same eligible stack ID appends to the winner's generation. A different ID
re-evaluates against the committed binding and returns a conflict. An invariant violation rolls
back the whole transaction.

### Current state and history

Within one generation, order each resource's comparable evidence by `observed_at` and its latest
collection outcome by `last_attempt_at`. For v2 require the timestamp appropriate to the outcome
for evidence to advance either baseline. For ties retain the first accepted entry. A newer
`ABSENT` shows absence while the previous observed value can be displayed as historical. A newer
failed attempt updates visibility and retains the last comparable evidence as stale. An older
snapshot can be appended when its generation is attributable, but older evidence cannot regress
its current value, latest outcome, or freshness. Track receipt time separately from observation
age. Use the same timestamp comparison for change derivation, excluding late regressions and
keeping generations separate. Legacy evidence without usable times remains readable in its
existing history and cannot override timed evidence in the current view.

### Migration preflight and owner decisions

The current schema permits multiple active installations under one customer and stores expectations
on every installation. Preflight lists customers without a target, customers with multiple active
rows, conflicting expectation tuples across all generations, and duplicate historical stack IDs.
Report the affected rows and require explicit resolutions before applying constraints. Migrate
after `0002_snapshot`. Preserve existing generation IDs, historical expectations, snapshot foreign
keys and JSON payloads. Version-dispatch stored v1 and v2 payloads when reading history, including
Observed Changes. Keep receipt times and snapshot IDs. Quiesce registration, close and intake
during cutover so the preflight and backfill refer to the same data.

| Owner decision when preflight finds exceptions | Alternatives and recommendation |
| --- | --- |
| Multiple active installations | If they represent one target, select the verified current generation and explicitly close the others with a recorded migration reason. If several represent genuinely distinct targets, approve a customer split with explicit generation placement. Keeping one customer simplifies continuity. A split reflects real target boundaries and changes identifiers and links. Verify each target before deciding. Never select by latest receipt or silently close rows. |
| Conflicting expectation tuples | If historical differences are corrections or legitimate retired targets, approve the canonical current tuple and keep each generation's original expectations. If differences represent distinct customers under one slug, approve a split and an explicit history mapping. Prefer keeping history in place where attribution is clear. A split must preserve the original publisher IDs in stored payloads and document the new ownership. |
| Customer without installations or duplicate historical stack IDs | Supply verified expectations for an empty customer and open its first generation. For duplicate IDs, explicitly determine which generation, if any, can continue active intake. Prefer closing ambiguous candidates and preserving all rows. If the same live stack must remain active despite a closed historical match, stop cutover for that customer until a disambiguation rule is approved. |
| Mixed publisher versions during rollout | Prefer coordinated upgrade and a backed-up rollback window before accepting v2 traffic. If old publishers must continue writing, approve a separate compatibility design that preserves the same lifecycle invariants. Legacy snapshot reads remain supported either way. |

These data exceptions block migration of an affected database until resolved. A clean database can
use the unambiguous backfill. The first worker follows v2 cutover and adds no lifecycle paths.
