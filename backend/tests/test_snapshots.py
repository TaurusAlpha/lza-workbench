"""Verify v2 intake, generation lifecycle, and timestamp-ordered status reads."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from test_registry import CUSTOMERS, create_customer, create_generation

from lza_registry.models import Generation, Snapshot


def snapshot_payload(customer: dict, *, observed_at: datetime | None = None) -> dict:
    now = datetime.now(UTC)
    observed_at = observed_at or now - timedelta(minutes=1)
    observation = {
        "outcome": "OBSERVED",
        "observed_at": observed_at.isoformat(),
        "last_attempt_at": observed_at.isoformat(),
    }
    return {
        "schema_version": 2,
        "customer_id": customer["id"],
        "collection_started_at": (observed_at - timedelta(seconds=30)).isoformat(),
        "management_account_id": customer["expected_management_account_id"],
        "home_region": customer["expected_home_region"],
        "configured_lza_version": "v1.14.0",
        "deployed_lza_version": "v1.13.0",
        "installer_stack": {
            "name": customer["expected_installer_stack_name"],
            "stack_id": (
                f"arn:aws:cloudformation:{customer['expected_home_region']}:"
                f"{customer['expected_management_account_id']}:stack/"
                f"{customer['expected_installer_stack_name']}/original"
            ),
            "status": "CREATE_COMPLETE",
            "observation": observation.copy(),
        },
        "configuration_repository": {
            "type": "git",
            "location": "https://git.example.com/team/config",
            "observation": observation.copy(),
        },
        "installer_pipeline": {
            "name": "Installer",
            "execution_id": "exec-first",
            "status": "Succeeded",
            "observation": observation.copy(),
        },
        "configuration_pipeline": {
            "name": "Configuration",
            "execution_id": None,
            "status": None,
            "observation": {
                "outcome": "ABSENT",
                "observed_at": observed_at.isoformat(),
                "last_attempt_at": observed_at.isoformat(),
            },
        },
    }


def snapshot_url(customer_id: str) -> str:
    return f"{CUSTOMERS}/{customer_id}/snapshots"


def post_snapshot(client: TestClient, customer_id: str, payload: dict):
    return client.post(snapshot_url(customer_id), json=payload)


@pytest.fixture
def snapshot_context(client: TestClient) -> tuple[dict, dict, dict]:
    customer = create_customer(client)
    generation = create_generation(client, customer["id"])
    return customer, generation, snapshot_payload(customer)


@pytest.mark.parametrize(
    ("field", "received"),
    [
        ("customer_id", "wrong-customer"),
        ("management_account_id", "999999999999"),
        ("home_region", "eu-west-2"),
        ("installer_stack.name", "different-stack"),
    ],
)
def test_rejects_target_identity_mismatch(
    client: TestClient,
    snapshot_context: tuple[dict, dict, dict],
    field: str,
    received: str,
) -> None:
    customer, _, payload = snapshot_context
    payload = deepcopy(payload)
    if field == "installer_stack.name":
        payload["installer_stack"]["name"] = received
    else:
        payload[field] = received
    response = post_snapshot(client, customer["id"], payload)
    assert response.status_code == 409
    assert field in response.json()["detail"]


def test_snapshot_requires_auth_and_registered_customer(
    client: TestClient, snapshot_context: tuple[dict, dict, dict]
) -> None:
    customer, _, payload = snapshot_context
    assert (
        client.post(
            snapshot_url(customer["id"]),
            json=payload,
            headers={"Authorization": "Bearer invalid"},
        ).status_code
        == 401
    )
    assert post_snapshot(client, "unknown", payload).status_code == 404


@pytest.mark.parametrize("version", [1, "2", True])
def test_rejects_non_v2_schema_version(
    client: TestClient,
    snapshot_context: tuple[dict, dict, dict],
    version: object,
) -> None:
    customer, _, payload = snapshot_context
    response = post_snapshot(client, customer["id"], payload | {"schema_version": version})
    assert response.status_code == 422
    assert "Unsupported schema_version" in response.json()["detail"]


def test_validation_does_not_echo_input(
    client: TestClient, snapshot_context: tuple[dict, dict, dict]
) -> None:
    customer, _, payload = snapshot_context
    secret_like_value = client.headers["Authorization"].removeprefix("Bearer ")
    payload["installer_stack"]["observation"][secret_like_value] = secret_like_value
    invalid = post_snapshot(client, customer["id"], payload)
    assert invalid.status_code == 422
    assert "Unknown field" in invalid.json()["detail"]
    assert secret_like_value not in invalid.text


def test_unbound_generation_binds_only_from_live_stack_observation(
    client: TestClient, snapshot_context: tuple[dict, dict, dict]
) -> None:
    customer, generation, payload = snapshot_context
    stack_observation = payload["installer_stack"]["observation"]
    stack_observation.update(
        outcome="ACCESS_DENIED",
        observed_at=None,
        last_attempt_at=datetime.now(UTC).isoformat(),
    )
    assert post_snapshot(client, customer["id"], payload).status_code == 201
    assert (
        client.get(f"{CUSTOMERS}/{customer['id']}/generations/{generation['id']}").json()[
            "installer_stack_id"
        ]
        is None
    )

    next_observed = datetime.now(UTC)
    payload["collection_started_at"] = (next_observed - timedelta(seconds=10)).isoformat()
    stack_observation.update(
        outcome="OBSERVED",
        observed_at=next_observed.isoformat(),
        last_attempt_at=next_observed.isoformat(),
    )
    assert post_snapshot(client, customer["id"], payload).status_code == 201
    changed_stack_id = payload["installer_stack"]["stack_id"].replace("/original", "/recreated")
    payload["installer_stack"]["stack_id"] = changed_stack_id
    conflict = post_snapshot(client, customer["id"], payload)
    assert conflict.status_code == 409
    assert "STACK_ID_CONFLICT" in conflict.json()["detail"]


def test_concurrent_first_stack_claims_share_one_generation(
    client: TestClient, snapshot_context: tuple[dict, dict, dict]
) -> None:
    customer, generation, original = snapshot_context
    recreated = deepcopy(original)
    recreated["installer_stack"]["stack_id"] = recreated["installer_stack"]["stack_id"].replace(
        "/original", "/recreated"
    )
    ready = Barrier(2, timeout=10)

    def publish(payload: dict) -> int:
        ready.wait()
        return post_snapshot(client, customer["id"], payload).status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(publish, [original, recreated])) == [201, 409]
    generations = client.get(f"{CUSTOMERS}/{customer['id']}/generations").json()
    assert [row["id"] for row in generations] == [generation["id"]]


def test_history_and_current_state_keep_latest_evidence_per_resource(
    client: TestClient, snapshot_context: tuple[dict, dict, dict]
) -> None:
    customer, generation, payload = snapshot_context
    first = post_snapshot(client, customer["id"], payload)
    assert first.status_code == 201, first.text

    second_time = datetime.now(UTC)
    latest = deepcopy(payload)
    latest["collection_started_at"] = (second_time - timedelta(seconds=10)).isoformat()
    for resource in (
        "installer_stack",
        "configuration_repository",
        "installer_pipeline",
        "configuration_pipeline",
    ):
        latest["installer_stack"]["observation"]["last_attempt_at"] = second_time.isoformat()
        latest[resource]["observation"]["last_attempt_at"] = second_time.isoformat()
        if latest[resource]["observation"]["outcome"] in ("OBSERVED", "ABSENT"):
            latest[resource]["observation"]["observed_at"] = second_time.isoformat()
    latest["installer_stack"]["observation"].update(outcome="ACCESS_DENIED", observed_at=None)
    latest["installer_stack"]["status"] = None
    latest["deployed_lza_version"] = None
    latest["configured_lza_version"] = "v1.15.0"
    latest["installer_pipeline"]["execution_id"] = "exec-new"
    accepted = post_snapshot(client, customer["id"], latest)
    assert accepted.status_code == 201, accepted.text

    with Session(client.app.state.engine) as session:
        history = session.scalars(
            select(Snapshot).where(Snapshot.generation_id == generation["id"]).order_by(Snapshot.id)
        ).all()
        assert len(history) == 2
        assert history[0].payload["installer_stack"]["status"] == "CREATE_COMPLETE"
        assert history[1].payload["installer_stack"]["status"] is None

    result = client.get(f"{CUSTOMERS}/{customer['id']}/status").json()
    assert result["last_received_at"] == accepted.json()["received_at"]
    stack = result["current_view"]["installer_stack"]
    assert stack["stale"] is True
    assert stack["latest_outcome"] == "ACCESS_DENIED"
    assert stack["value"]["status"] == "CREATE_COMPLETE"
    assert stack["age_seconds"] >= 60
    assert result["current_view"]["configured_lza_version"]["value"] == "v1.14.0"
    assert result["current_view"]["deployed_lza_version"]["stale"] is True
    assert result["current_view"]["installer_pipeline"]["value"]["execution_id"] == "exec-new"


def test_late_observation_does_not_regress_current_state(
    client: TestClient, snapshot_context: tuple[dict, dict, dict]
) -> None:
    customer, _, initial = snapshot_context
    newer_time = datetime.now(UTC)
    newer = deepcopy(initial)
    newer["collection_started_at"] = (newer_time - timedelta(seconds=5)).isoformat()
    for resource in (
        "installer_stack",
        "configuration_repository",
        "installer_pipeline",
        "configuration_pipeline",
    ):
        newer["installer_stack"]["observation"]["observed_at"] = newer_time.isoformat()
        newer["installer_stack"]["observation"]["last_attempt_at"] = newer_time.isoformat()
        newer[resource]["observation"]["observed_at"] = newer_time.isoformat()
        newer[resource]["observation"]["last_attempt_at"] = newer_time.isoformat()
    newer["configured_lza_version"] = "v1.16.0"
    assert post_snapshot(client, customer["id"], initial).status_code == 201
    assert post_snapshot(client, customer["id"], newer).status_code == 201

    late_time = newer_time - timedelta(seconds=30)
    late = deepcopy(newer)
    late["collection_started_at"] = (late_time - timedelta(seconds=5)).isoformat()
    for resource in (
        "installer_stack",
        "configuration_repository",
        "installer_pipeline",
        "configuration_pipeline",
    ):
        late[resource]["observation"]["observed_at"] = late_time.isoformat()
        late[resource]["observation"]["last_attempt_at"] = late_time.isoformat()
    late["configured_lza_version"] = "v1.15.0"
    assert post_snapshot(client, customer["id"], late).status_code == 201
    current = client.get(f"{CUSTOMERS}/{customer['id']}/status").json()["current_view"]
    assert current["configured_lza_version"]["value"] == "v1.16.0"


def test_generation_boundary_blocks_old_stack_and_opens_successor(
    client: TestClient,
    snapshot_context: tuple[dict, dict, dict],
) -> None:
    customer, first_generation, payload = snapshot_context
    assert post_snapshot(client, customer["id"], payload).status_code == 201
    close_url = f"{CUSTOMERS}/{customer['id']}/generations/{first_generation['id']}/close"
    assert client.post(close_url, json={"reason": "Reinstall"}).status_code == 200
    with Session(client.app.state.engine) as session:
        session.execute(
            update(Generation)
            .where(Generation.id == first_generation["id"])
            .values(closed_at=datetime.now(UTC) - timedelta(minutes=6))
        )
        session.commit()

    delayed = deepcopy(payload)
    delayed["collection_started_at"] = datetime.now(UTC).isoformat()
    conflict = post_snapshot(client, customer["id"], delayed)
    assert conflict.status_code == 409
    assert "CLOSED_GENERATION" in conflict.json()["detail"]

    successor = deepcopy(payload)
    now = datetime.now(UTC)
    successor["collection_started_at"] = (now - timedelta(seconds=5)).isoformat()
    successor["installer_stack"]["stack_id"] = successor["installer_stack"]["stack_id"].replace(
        "/original", "/successor"
    )
    for resource in (
        "installer_stack",
        "configuration_repository",
        "installer_pipeline",
        "configuration_pipeline",
    ):
        successor[resource]["observation"]["observed_at"] = now.isoformat()
        successor[resource]["observation"]["last_attempt_at"] = now.isoformat()
    response = post_snapshot(client, customer["id"], successor)
    assert response.status_code == 201, response.text
    generations = client.get(f"{CUSTOMERS}/{customer['id']}/generations").json()
    assert len(generations) == 2
    assert sum(row["status"] == "ACTIVE" for row in generations) == 1


def test_no_active_generation_requires_observed_stack(
    client: TestClient, snapshot_context: tuple[dict, dict, dict]
) -> None:
    customer, generation, payload = snapshot_context
    close = f"{CUSTOMERS}/{customer['id']}/generations/{generation['id']}/close"
    assert client.post(close, json={"reason": "Manual close"}).status_code == 200
    with Session(client.app.state.engine) as session:
        session.execute(
            update(Generation)
            .where(Generation.id == generation["id"])
            .values(closed_at=datetime.now(UTC) - timedelta(minutes=6))
        )
        session.commit()
    absent = deepcopy(payload)
    absent["installer_stack"]["observation"].update(
        outcome="ABSENT",
        observed_at=datetime.now(UTC).isoformat(),
        last_attempt_at=datetime.now(UTC).isoformat(),
    )
    absent["installer_stack"]["stack_id"] = None
    absent["collection_started_at"] = (datetime.now(UTC) - timedelta(seconds=5)).isoformat()
    response = post_snapshot(client, customer["id"], absent)
    assert response.status_code == 409
    assert "NO_ACTIVE_GENERATION" in response.json()["detail"]
