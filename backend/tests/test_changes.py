"""Verify generation-scoped observed changes and per-resource observation ordering."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from test_registry import CUSTOMERS, create_customer, create_generation
from test_snapshots import snapshot_payload, snapshot_url

from lza_registry.changes import AcceptedSnapshot, derive_changes
from lza_registry.models import Snapshot
from lza_registry.snapshot_schema import SnapshotIntake

OBSERVED_AT = datetime(2026, 12, 12, 9, 30, 0, 123456, tzinfo=UTC)
RECEIVED_AT = OBSERVED_AT + timedelta(minutes=1)
STACK_STATUS = "installer_stack.status"
STACK_OUTCOME = "installer_stack.observation.outcome"
PIPELINE_OUTCOME = "installer_pipeline.observation.outcome"
PIPELINE_STATUS = "installer_pipeline.status"
EXECUTION_ID = "installer_pipeline.execution_id"
PIPELINE_NAME = "installer_pipeline.name"


def accepted_snapshots(updates: list[dict]) -> list[AcceptedSnapshot]:
    payload = {
        "schema_version": 2,
        "customer_id": "customer",
        "collection_started_at": OBSERVED_AT - timedelta(seconds=1),
        "management_account_id": "111111111111",
        "home_region": "eu-west-1",
        "configured_lza_version": "release/v1.15.0",
        "deployed_lza_version": "v1.14.0",
        "installer_stack": {
            "name": "Installer",
            "stack_id": None,
            "status": "UPDATE_COMPLETE",
        },
        "configuration_repository": {
            "type": "git",
            "location": "https://example.com/source",
        },
        "installer_pipeline": {
            "name": "Installer",
            "status": "Succeeded",
            "execution_id": "execution-1",
        },
        "configuration_pipeline": {
            "name": "Configuration",
            "status": "Succeeded",
            "execution_id": "execution-1",
        },
    }
    snapshots = []
    for snapshot_id, update in enumerate([{}, *updates], start=1):
        payload = deepcopy(payload)
        observation_at = OBSERVED_AT + timedelta(seconds=snapshot_id - 1)
        payload["collection_started_at"] = observation_at - timedelta(seconds=1)
        for resource in (
            "installer_stack",
            "configuration_repository",
            "installer_pipeline",
            "configuration_pipeline",
        ):
            payload[resource]["observation"] = {
                "outcome": "OBSERVED",
                "observed_at": observation_at,
                "last_attempt_at": observation_at,
            }
        for path, value in update.items():
            *parents, field = path.split(".")
            resource = payload
            for parent in parents:
                resource = resource[parent]
            resource[field] = value
        snapshots.append(
            AcceptedSnapshot(
                snapshot_id=snapshot_id,
                received_at=RECEIVED_AT + timedelta(seconds=snapshot_id),
                payload=SnapshotIntake.model_validate(payload),
                generation_id="generation",
            )
        )
    return snapshots


@pytest.mark.parametrize(
    ("updates", "expected"),
    [
        pytest.param([], [], id="first-baseline"),
        pytest.param(
            [{"configured_lza_version": "v1.15.0"}], [], id="release-prefix-normalization"
        ),
        pytest.param(
            [{"configured_lza_version": "release/v1.16.0"}, {"deployed_lza_version": "v1.16.0"}],
            [
                ("configured_lza_version", "version_change", "INFO", "v1.15.0", "v1.16.0", 1, 2),
                ("deployed_lza_version", "version_change", "INFO", "v1.14.0", "v1.16.0", 2, 3),
            ],
            id="independent-versions",
        ),
        pytest.param(
            [
                {STACK_STATUS: "UPDATE_FAILED"},
                {STACK_STATUS: "UPDATE_ROLLBACK_COMPLETE"},
                {STACK_STATUS: "UPDATE_COMPLETE"},
            ],
            [
                (
                    STACK_STATUS,
                    "stack_status_change",
                    "WARNING",
                    "UPDATE_COMPLETE",
                    "UPDATE_FAILED",
                    1,
                    2,
                ),
                (
                    STACK_STATUS,
                    "stack_status_change",
                    "WARNING",
                    "UPDATE_FAILED",
                    "UPDATE_ROLLBACK_COMPLETE",
                    2,
                    3,
                ),
                (
                    STACK_STATUS,
                    "stack_status_change",
                    "INFO",
                    "UPDATE_ROLLBACK_COMPLETE",
                    "UPDATE_COMPLETE",
                    3,
                    4,
                ),
            ],
            id="settled-stack-status-severity",
        ),
        pytest.param(
            [
                {STACK_STATUS: "UPDATE_IN_PROGRESS", PIPELINE_STATUS: "InProgress"},
                {PIPELINE_STATUS: "Stopping"},
                {STACK_STATUS: "UPDATE_COMPLETE", PIPELINE_STATUS: "Succeeded"},
            ],
            [],
            id="intermediate-states",
        ),
        pytest.param(
            [
                {
                    STACK_OUTCOME: "ABSENT",
                    STACK_STATUS: None,
                },
                {
                    STACK_OUTCOME: "OBSERVED",
                    STACK_STATUS: "CREATE_COMPLETE",
                    "deployed_lza_version": "v1.16.0",
                },
                {STACK_STATUS: "UPDATE_COMPLETE"},
            ],
            [
                ("installer_stack", "resource_absent", "WARNING", "observed", "absent", 1, 2),
                ("installer_stack", "resource_reappeared", "INFO", "absent", "observed", 2, 3),
                (
                    STACK_STATUS,
                    "stack_status_change",
                    "INFO",
                    "CREATE_COMPLETE",
                    "UPDATE_COMPLETE",
                    3,
                    4,
                ),
            ],
            id="absence-and-reappearance-reset",
        ),
        pytest.param(
            [
                {
                    "configuration_repository.type": "s3",
                    "configuration_repository.location": "s3://example/config",
                }
            ],
            [
                (
                    "configuration_repository",
                    "repository_change",
                    "INFO",
                    "git: https://example.com/source",
                    "s3: s3://example/config",
                    1,
                    2,
                )
            ],
            id="combined-repository-change",
        ),
        pytest.param(
            [
                {PIPELINE_NAME: "NewInstaller", PIPELINE_STATUS: "Failed"},
                {PIPELINE_STATUS: "Succeeded"},
            ],
            [
                (
                    "installer_pipeline.name",
                    "pipeline_identity_change",
                    "INFO",
                    "Installer",
                    "NewInstaller",
                    1,
                    2,
                ),
                (
                    "installer_pipeline.status",
                    "pipeline_result_change",
                    "INFO",
                    "Failed",
                    "Succeeded",
                    2,
                    3,
                ),
            ],
            id="pipeline-name-resets-result",
        ),
        pytest.param(
            [
                {PIPELINE_STATUS: "Failed", EXECUTION_ID: "execution-2"},
                {PIPELINE_STATUS: "Succeeded", EXECUTION_ID: "execution-3"},
                {EXECUTION_ID: "execution-4"},
            ],
            [
                (
                    "installer_pipeline.status",
                    "pipeline_result_change",
                    "WARNING",
                    "Succeeded",
                    "Failed",
                    1,
                    2,
                ),
                (
                    "installer_pipeline.status",
                    "pipeline_result_change",
                    "INFO",
                    "Failed",
                    "Succeeded",
                    2,
                    3,
                ),
            ],
            id="pipeline-failure-recovery-and-repeat",
        ),
        pytest.param(
            [{"deployed_lza_version": None}, {"deployed_lza_version": "v1.16.0"}],
            [("deployed_lza_version", "version_change", "INFO", "v1.14.0", "v1.16.0", 1, 3)],
            id="null-keeps-baseline",
        ),
    ],
)
def test_derive_changes(updates: list[dict], expected: list[tuple]) -> None:
    snapshots = accepted_snapshots(updates)
    changes = derive_changes(snapshots)

    assert [
        (
            change.field,
            change.category,
            change.severity,
            change.previous_value,
            change.current_value,
            change.previous_snapshot_id,
            change.current_snapshot_id,
        )
        for change in changes
    ] == expected
    for change in changes:
        assert change.actor == "unknown"
        assert change.customer_id == "customer"
        assert change.generation_id == "generation"
        assert change.received_at == snapshots[change.current_snapshot_id - 1].received_at


@pytest.mark.parametrize(
    "outcome", ["ACCESS_DENIED", "AUTH_UNAVAILABLE", "COLLECTION_FAILED", "NOT_COLLECTED"]
)
def test_visibility_gap_retains_settled_baseline(outcome: str) -> None:
    snapshots = accepted_snapshots(
        [
            {
                STACK_OUTCOME: outcome,
                "installer_stack.observation.observed_at": None,
                "configured_lza_version": "v1.16.0",
                PIPELINE_OUTCOME: outcome,
                "installer_pipeline.observation.observed_at": None,
                PIPELINE_NAME: "Unverified",
            },
            {STACK_OUTCOME: "OBSERVED", PIPELINE_OUTCOME: "OBSERVED", PIPELINE_NAME: "Next"},
        ]
    )
    assert derive_changes(snapshots[:2]) == []
    assert {
        (
            change.field,
            change.previous_value,
            change.current_value,
            change.previous_snapshot_id,
            change.current_snapshot_id,
        )
        for change in derive_changes(snapshots)
    } == {
        ("configured_lza_version", "v1.15.0", "v1.16.0", 1, 3),
        ("installer_pipeline.name", "Installer", "Next", 1, 3),
    }


def test_pipeline_execution_ids_are_context() -> None:
    [change] = derive_changes(
        accepted_snapshots([{PIPELINE_STATUS: "Failed", EXECUTION_ID: "execution-2"}])
    )
    assert change.context is not None
    assert change.context.previous_execution_id == "execution-1"
    assert change.context.current_execution_id == "execution-2"


def test_change_feed_is_generation_scoped(
    client: TestClient,
) -> None:
    customer = create_customer(client)
    generation = create_generation(client, customer["id"])
    first = snapshot_payload(
        customer,
        observed_at=datetime.now(UTC) - timedelta(minutes=2),
    )
    first["collection_started_at"] = (datetime.now(UTC) - timedelta(minutes=3)).isoformat()
    assert client.post(snapshot_url(customer["id"]), json=first).status_code == 201

    later_time = datetime.now(UTC)
    later = deepcopy(first)
    later["collection_started_at"] = (later_time - timedelta(seconds=10)).isoformat()
    for resource in (
        "installer_stack",
        "configuration_repository",
        "installer_pipeline",
        "configuration_pipeline",
    ):
        later[resource]["observation"]["observed_at"] = later_time.isoformat()
        later[resource]["observation"]["last_attempt_at"] = later_time.isoformat()
    later["configured_lza_version"] = "v1.15.0"
    later["installer_stack"]["status"] = "UPDATE_FAILED"
    receipt = client.post(snapshot_url(customer["id"]), json=later)
    assert receipt.status_code == 201, receipt.text

    generation_changes_url = f"{CUSTOMERS}/{customer['id']}/generations/{generation['id']}/changes"
    result = client.get(generation_changes_url).json()
    assert result["total"] == 2
    assert {change["field"] for change in result["items"]} == {
        "configured_lza_version",
        "installer_stack.status",
    }
    assert all(change["generation_id"] == generation["id"] for change in result["items"])
    assert all(change["received_at"] == receipt.json()["received_at"] for change in result["items"])
    assert client.get(generation_changes_url, params={"limit": 1, "offset": 1}).json() == {
        "items": result["items"][1:],
        "total": 2,
    }

    feed = "/api/v1/changes"
    combined = client.get(feed, params={"customer_id": customer["id"]}).json()
    assert combined == result
    filtered = client.get(
        feed,
        params={
            "customer_id": customer["id"],
            "generation_id": generation["id"],
            "severity": "WARNING",
            "since": receipt.json()["received_at"],
        },
    ).json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["field"] == "installer_stack.status"


def test_changes_endpoints_validate_queries_and_require_authentication(
    client: TestClient,
) -> None:
    feed = "/api/v1/changes"
    for query in (
        "limit=201",
        "limit=0",
        "offset=-1",
        "severity=ERROR",
        "since=2026-12-12T10:00:00",
    ):
        assert client.get(f"{feed}?{query}").status_code == 422
    client.headers.clear()
    assert client.get(feed).status_code == 401


def test_late_resource_evidence_is_excluded_from_changes() -> None:
    snapshots = accepted_snapshots(
        [
            {"configured_lza_version": "v1.16.0"},
            {
                "configured_lza_version": "v1.15.0",
                "installer_stack.observation.observed_at": OBSERVED_AT
                + timedelta(seconds=1, microseconds=-1),
                "installer_stack.observation.last_attempt_at": OBSERVED_AT
                + timedelta(seconds=1, microseconds=-1),
            },
        ]
    )
    changes = derive_changes(snapshots)
    assert [(change.previous_value, change.current_value) for change in changes] == [
        ("v1.15.0", "v1.16.0")
    ]


def test_history_orders_evidence_by_observation_and_feed_by_receipt(
    client: TestClient,
) -> None:
    customer = create_customer(client)
    generation = create_generation(client, customer["id"])
    receipts = [0, 20, 10, 30]
    versions = ["v1.14.0", "v1.15.0", "v1.16.0", "v1.17.0"]
    evidence = [0, 20, 10, 30]
    ids = []
    with Session(client.app.state.engine) as session:
        for receipt_seconds, version, evidence_seconds in zip(
            receipts, versions, evidence, strict=True
        ):
            payload = snapshot_payload(
                customer, observed_at=OBSERVED_AT + timedelta(seconds=evidence_seconds)
            )
            payload["configured_lza_version"] = version
            snapshot = Snapshot(
                generation_id=generation["id"],
                received_at=RECEIVED_AT + timedelta(seconds=receipt_seconds),
                payload=SnapshotIntake.model_validate(payload).model_dump(mode="json"),
            )
            session.add(snapshot)
            session.flush()
            ids.append(snapshot.id)
        session.commit()

    response = client.get(f"{CUSTOMERS}/{customer['id']}/generations/{generation['id']}/changes")
    assert response.status_code == 200
    assert [
        (item["previous_snapshot_id"], item["current_snapshot_id"])
        for item in response.json()["items"]
    ] == [(ids[1], ids[3]), (ids[0], ids[1])]
