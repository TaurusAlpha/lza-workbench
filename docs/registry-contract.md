# Registry snapshot contract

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
