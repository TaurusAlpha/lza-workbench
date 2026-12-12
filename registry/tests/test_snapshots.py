"""Verify snapshot intake, history, and installation reads against PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_registry import INSTALLATIONS, create_customer, create_installation

from lza_registry.models import Snapshot


@pytest.fixture
def snapshot_body(client: TestClient) -> dict:
    customer = create_customer(client)
    installation = create_installation(client, customer["id"])
    observed = {
        "outcome": "OBSERVED",
        "observed_at": (datetime.now(UTC) - timedelta(minutes=1)).isoformat(),
        "last_attempt_at": None,
    }
    return {
        "schema_version": 1,
        "customer_id": customer["id"],
        "installation_id": installation["id"],
        "management_account_id": installation["expected_management_account_id"],
        "home_region": installation["expected_home_region"],
        "configured_lza_version": "v1.14.0",
        "deployed_lza_version": "v1.13.0",
        "installer_stack": {
            "name": installation["expected_installer_stack_name"],
            "stack_id": (
                f"arn:aws:cloudformation:eu-west-1:{installation['expected_management_account_id']}"
                ":stack/AWSAccelerator-InstallerStack/original"
            ),
            "status": "CREATE_COMPLETE",
            "observation": observed.copy(),
        },
        "configuration_repository": {
            "type": "git",
            "location": "https://git.example.com/team/config",
            "observation": observed.copy(),
        },
        "installer_pipeline": {
            "name": "Installer",
            "execution_id": "exec-first",
            "status": "Succeeded",
            "observation": observed.copy(),
        },
        "configuration_pipeline": {
            "name": "Configuration",
            "execution_id": None,
            "status": None,
            "observation": {"outcome": "ABSENT", "observed_at": None, "last_attempt_at": None},
        },
    }


def snapshot_url(body: dict) -> str:
    return f"{INSTALLATIONS}/{body['installation_id']}/snapshots"


@pytest.mark.parametrize(
    ("field", "received"),
    [
        ("installation_id", "wrong-installation"),
        ("customer_id", "wrong-customer"),
        ("management_account_id", "999999999999"),
        ("management_account_id", None),
        ("home_region", "eu-west-2"),
        ("installer_stack.name", "different-stack"),
    ],
)
def test_rejects_registration_mismatch(
    client: TestClient, snapshot_body: dict, field: str, received: str | None
) -> None:
    url = snapshot_url(snapshot_body)
    if field == "installer_stack.name":
        snapshot_body["installer_stack"]["name"] = received
    else:
        snapshot_body[field] = received
    response = client.post(url, json=snapshot_body)
    assert response.status_code == 409
    assert field in response.json()["detail"]
    assert "Expected" in response.json()["detail"]
    assert repr(received) in response.json()["detail"]


def test_snapshot_requires_auth_and_registered_active_installation(
    client: TestClient, snapshot_body: dict
) -> None:
    assert (
        client.post(
            snapshot_url(snapshot_body),
            json=snapshot_body,
            headers={"Authorization": "Bearer unused-and-invalid"},
        ).status_code
        == 401
    )
    unknown = client.post(f"{INSTALLATIONS}/unknown/snapshots", json=snapshot_body)
    assert unknown.status_code == 404
    client.post(f"{INSTALLATIONS}/{snapshot_body['installation_id']}/close")
    closed = client.post(snapshot_url(snapshot_body), json=snapshot_body)
    assert closed.status_code == 409
    assert "Register a new installation" in closed.json()["detail"]


@pytest.mark.parametrize("version", [2, "1", True])
def test_rejection_lists_supported_schema_versions(
    client: TestClient, snapshot_body: dict, version: object
) -> None:
    response = client.post(
        snapshot_url(snapshot_body), json=snapshot_body | {"schema_version": version}
    )
    assert response.status_code == 422
    assert "Supported versions: 1" in response.json()["detail"]


def test_rejection_does_not_echo_input(client: TestClient, snapshot_body: dict) -> None:
    token = client.headers["Authorization"].removeprefix("Bearer ")
    snapshot_body["installer_stack"]["observation"][token] = token
    invalid = client.post(snapshot_url(snapshot_body), json=snapshot_body)
    assert invalid.status_code == 422
    assert "Unknown field" in invalid.json()["detail"]
    assert token not in invalid.text
    snapshot_body["installer_stack"]["observation"].pop(token)
    snapshot_body["customer_id"] = token
    conflict = client.post(snapshot_url(snapshot_body), json=snapshot_body)
    assert conflict.status_code == 409
    assert token not in conflict.text


def test_binds_first_observed_stack_and_rejects_recreation(
    client: TestClient, snapshot_body: dict
) -> None:
    url = snapshot_url(snapshot_body)
    detail_url = url.removesuffix("/snapshots")
    stack = snapshot_body["installer_stack"]
    original = stack["stack_id"]
    stack["observation"]["outcome"] = "ACCESS_DENIED"
    assert client.post(url, json=snapshot_body).status_code == 201
    assert client.get(detail_url).json()["installer_stack_id"] is None

    stack["observation"]["outcome"] = "OBSERVED"
    assert client.post(url, json=snapshot_body).status_code == 201
    stack["stack_id"] = original.replace("original", "recreated")
    result = client.post(url, json=snapshot_body)
    assert result.status_code == 409
    assert "recreated" in result.json()["detail"]
    assert client.get(detail_url).json()["installer_stack_id"] == original


def test_concurrent_first_stack_claims_have_one_winner(
    client: TestClient, snapshot_body: dict
) -> None:
    recreated = deepcopy(snapshot_body)
    stack = recreated["installer_stack"]
    stack["stack_id"] = stack["stack_id"].replace("original", "recreated")
    start = Barrier(2, timeout=10)

    def publish(body: dict) -> int:
        start.wait()
        return client.post(snapshot_url(body), json=body).status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(publish, [snapshot_body, recreated])) == [201, 409]


def test_snapshot_history_and_per_resource_staleness(
    client: TestClient, snapshot_body: dict
) -> None:
    url = snapshot_url(snapshot_body)
    assert client.post(url, json=snapshot_body).status_code == 201
    latest = deepcopy(snapshot_body)
    latest["installer_stack"]["observation"]["outcome"] = "ACCESS_DENIED"
    latest["installer_stack"]["status"] = None
    latest["deployed_lza_version"] = None
    latest["configured_lza_version"] = "v1.15.0"
    latest["installer_pipeline"]["execution_id"] = "exec-new"
    accepted = client.post(url, json=latest)
    assert accepted.status_code == 201

    with Session(client.app.state.engine) as session:
        history = session.scalars(
            select(Snapshot)
            .where(Snapshot.installation_id == snapshot_body["installation_id"])
            .order_by(Snapshot.id)
        ).all()
        assert len(history) == 2
        assert history[0].payload["installer_stack"]["status"] == "CREATE_COMPLETE"
        assert history[1].payload["installer_stack"]["status"] is None

    result = client.get(url.removesuffix("/snapshots")).json()
    assert result["customer_name"] == "Example Customer"
    assert result["last_received_at"] == accepted.json()["received_at"]
    assert result["stale"] is False
    view = result["current_view"]
    stack = view["installer_stack"]
    assert stack["stale"] is True
    assert stack["latest_outcome"] == "ACCESS_DENIED"
    assert stack["value"]["status"] == "CREATE_COMPLETE"
    assert stack["age_seconds"] >= 60
    assert view["configured_lza_version"]["value"] == "v1.14.0"
    assert view["deployed_lza_version"]["value"] == "v1.13.0"
    assert view["deployed_lza_version"]["stale"] is True
    assert view["installer_pipeline"]["value"]["execution_id"] == "exec-new"
    assert view["installer_pipeline"]["stale"] is False
    assert view["configuration_pipeline"]["value"] is None
    assert view["configuration_pipeline"]["latest_outcome"] == "ABSENT"


def test_installation_freshness_and_listing_filters(
    client: TestClient, snapshot_body: dict
) -> None:
    installation_id = snapshot_body["installation_id"]
    detail = f"{INSTALLATIONS}/{installation_id}"
    result = client.get(detail).json()
    assert result["last_received_at"] is None
    assert result["stale"] is True

    with Session(client.app.state.engine) as session:
        session.add(
            Snapshot(
                installation_id=installation_id,
                payload=snapshot_body,
                received_at=datetime.now(UTC) - timedelta(hours=25),
            )
        )
        session.commit()
    assert client.get(detail).json()["seconds_since_last_snapshot"] >= 25 * 3600
    assert client.get(detail).json()["stale"] is True

    closed = create_installation(client, snapshot_body["customer_id"])
    client.post(f"{INSTALLATIONS}/{closed['id']}/close")
    other = create_customer(client)
    create_installation(client, other["id"])
    params = {"customer_id": snapshot_body["customer_id"], "status": "ACTIVE"}
    result = client.get(INSTALLATIONS, params=params)
    assert result.status_code == 200
    assert [row["id"] for row in result.json()] == [installation_id]
    assert result.json()[0]["stale"] is True
    params["status"] = "CLOSED"
    assert [row["id"] for row in client.get(INSTALLATIONS, params=params).json()] == [closed["id"]]
