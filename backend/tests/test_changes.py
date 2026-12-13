"""Verify observed changes against the published snapshot comparison rules."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from test_registry import INSTALLATIONS, create_installation
from test_snapshots import snapshot_body as snapshot_body
from test_snapshots import snapshot_url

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
    observation = {"outcome": "OBSERVED", "observed_at": OBSERVED_AT, "last_attempt_at": None}
    pipeline = {"name": "Installer", "status": "Succeeded", "execution_id": "execution-1"}
    payload = {
        "schema_version": 1,
        "customer_id": "customer",
        "installation_id": "installation",
        "management_account_id": "111111111111",
        "home_region": "eu-west-1",
        "configured_lza_version": "release/v1.15.0",
        "deployed_lza_version": "v1.14.0",
        "installer_stack": {
            "name": "Installer",
            "stack_id": None,
            "status": "UPDATE_COMPLETE",
            "observation": observation.copy(),
        },
        "configuration_repository": {
            "type": "git",
            "location": "https://example.com/source",
            "observation": observation.copy(),
        },
        "installer_pipeline": pipeline | {"observation": observation.copy()},
        "configuration_pipeline": pipeline
        | {"name": "Configuration", "observation": observation.copy()},
    }
    snapshots = []
    for snapshot_id, update in enumerate([{}, *updates], start=1):
        payload = deepcopy(payload)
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
                    "installer_stack.observation.observed_at": None,
                },
                {
                    STACK_OUTCOME: "OBSERVED",
                    STACK_STATUS: "CREATE_COMPLETE",
                    "deployed_lza_version": "v1.16.0",
                    "installer_stack.observation.observed_at": OBSERVED_AT,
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
                    PIPELINE_NAME,
                    "pipeline_identity_change",
                    "INFO",
                    "Installer",
                    "NewInstaller",
                    1,
                    2,
                ),
                (PIPELINE_STATUS, "pipeline_result_change", "INFO", "Failed", "Succeeded", 2, 3),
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
                (PIPELINE_STATUS, "pipeline_result_change", "WARNING", "Succeeded", "Failed", 1, 2),
                (PIPELINE_STATUS, "pipeline_result_change", "INFO", "Failed", "Succeeded", 2, 3),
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
        assert change.installation_id == "installation"
        assert change.received_at == snapshots[change.current_snapshot_id - 1].received_at
        assert change.observed_at == (None if change.current_value == "absent" else OBSERVED_AT)


@pytest.mark.parametrize(
    "outcome", ["ACCESS_DENIED", "AUTH_UNAVAILABLE", "COLLECTION_FAILED", "NOT_COLLECTED"]
)
def test_visibility_gap_retains_settled_baseline(outcome: str) -> None:
    snapshots = accepted_snapshots(
        [
            {
                STACK_OUTCOME: outcome,
                "configured_lza_version": "v1.16.0",
                PIPELINE_OUTCOME: outcome,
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
        (PIPELINE_NAME, "Installer", "Next", 1, 3),
    }


def test_pipeline_execution_ids_are_context() -> None:
    [change] = derive_changes(
        accepted_snapshots([{PIPELINE_STATUS: "Failed", EXECUTION_ID: "execution-2"}])
    )
    assert change.context is not None
    assert change.context.previous_execution_id == "execution-1"
    assert change.context.current_execution_id == "execution-2"


def test_changes_endpoints_include_closed_installations_and_filter_before_pagination(
    client: TestClient, snapshot_body: dict
) -> None:
    first_installation = snapshot_body["installation_id"]
    customer_id = snapshot_body["customer_id"]
    second = create_installation(client, customer_id)
    other_body = snapshot_body | {"installation_id": second["id"]}
    posts = [
        snapshot_body,
        other_body,
        snapshot_body
        | {
            "configured_lza_version": "v1.16.0",
            "installer_stack": snapshot_body["installer_stack"] | {"status": "UPDATE_FAILED"},
        },
        other_body | {"configured_lza_version": "v1.16.0"},
    ]
    receipts = []
    for body in posts:
        response = client.post(snapshot_url(body), json=body)
        assert response.status_code == 201, response.text
        receipts.append(response.json()["received_at"])
    assert client.post(f"{INSTALLATIONS}/{first_installation}/close").status_code == 200

    installation_url = f"{INSTALLATIONS}/{first_installation}/changes"
    result = client.get(installation_url).json()
    assert result["total"] == 2
    assert {item["field"] for item in result["items"]} == {
        "configured_lza_version",
        "installer_stack.status",
    }
    assert all(item["received_at"] == receipts[2] for item in result["items"])
    assert client.get(installation_url, params={"limit": 1, "offset": 1}).json() == {
        "items": result["items"][1:],
        "total": 2,
    }

    feed = "/api/v1/changes"
    combined = client.get(feed, params={"customer_id": customer_id}).json()
    assert combined["total"] == 3
    assert [item["installation_id"] for item in combined["items"]] == [
        second["id"],
        first_installation,
        first_installation,
    ]
    filtered = client.get(
        feed,
        params={
            "customer_id": customer_id,
            "installation_id": first_installation,
            "severity": "WARNING",
            "since": receipts[2],
        },
    ).json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["field"] == "installer_stack.status"
    assert client.get(feed, params={"customer_id": customer_id, "since": receipts[-1]}).json() == {
        "items": combined["items"][:1],
        "total": 1,
    }


def test_changes_endpoints_validate_queries_and_require_authentication(client: TestClient) -> None:
    installation_path = f"{INSTALLATIONS}/unknown/changes"
    feed = "/api/v1/changes"
    assert client.get(installation_path).status_code == 404
    for query in (
        "limit=201",
        "limit=0",
        "offset=-1",
        "severity=ERROR",
        "since=2026-12-12T10:00:00",
    ):
        assert client.get(f"{feed}?{query}").status_code == 422
    client.headers.clear()
    assert client.get(installation_path).status_code == 401
    assert client.get(feed).status_code == 401


def test_history_compares_by_snapshot_id_and_presents_by_receipt(
    client: TestClient, snapshot_body: dict
) -> None:
    installation_id = snapshot_body["installation_id"]
    receipts = [0, 20, 10, 20]
    versions = ["v1.14.0", "v1.15.0", "v1.16.0", "v1.17.0"]
    ids = []
    with Session(client.app.state.engine) as session:
        for seconds, version in zip(receipts, versions, strict=True):
            payload = SnapshotIntake.model_validate(
                snapshot_body | {"configured_lza_version": version}
            )
            snapshot = Snapshot(
                installation_id=installation_id,
                received_at=RECEIVED_AT + timedelta(seconds=seconds),
                payload=payload.model_dump(mode="json"),
            )
            session.add(snapshot)
            session.flush()
            ids.append(snapshot.id)
        session.commit()

    response = client.get(f"{INSTALLATIONS}/{installation_id}/changes")
    assert response.status_code == 200
    assert [
        (item["previous_snapshot_id"], item["current_snapshot_id"])
        for item in response.json()["items"]
    ] == [(ids[2], ids[3]), (ids[0], ids[1]), (ids[1], ids[2])]
