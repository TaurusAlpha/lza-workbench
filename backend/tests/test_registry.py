"""Verify the customer-centric registry API against PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from lza_registry.main import app

CUSTOMERS = "/api/v1/customers"
TARGET = {
    "expected_management_account_id": "012345678901",
    "expected_home_region": "eu-west-1",
    "expected_installer_stack_name": "AWSAccelerator-InstallerStack",
}


def customer_body(**fields: object) -> dict:
    return {
        "id": uuid4().hex,
        "display_name": "Example Customer",
        **TARGET,
        **fields,
    }


def create_customer(client: TestClient, **fields: object) -> dict:
    result = client.post(CUSTOMERS, json=customer_body(**fields))
    assert result.status_code == 201, result.text
    return result.json()


def create_generation(client: TestClient, customer_id: str) -> dict:
    response = client.get(f"{CUSTOMERS}/{customer_id}/generations")
    assert response.status_code == 200
    return next(row for row in response.json() if row["status"] == "ACTIVE")


@pytest.mark.parametrize("token", [None, "x" * 23])
def test_startup_rejects_missing_or_short_token(
    monkeypatch: pytest.MonkeyPatch, token: str | None
) -> None:
    if token is None:
        monkeypatch.delenv("REGISTRY_ADMIN_TOKEN", raising=False)
    else:
        monkeypatch.setenv("REGISTRY_ADMIN_TOKEN", token)
    with pytest.raises(RuntimeError, match="REGISTRY_ADMIN_TOKEN"), TestClient(app):
        pass


def test_health_and_admin_authentication(client: TestClient) -> None:
    client.headers.clear()
    assert client.get("/healthz").json() == {"status": "ok"}
    endpoints = [
        ("POST", CUSTOMERS),
        ("GET", CUSTOMERS),
        ("GET", f"{CUSTOMERS}/example"),
        ("GET", f"{CUSTOMERS}/example/generations"),
        ("GET", f"{CUSTOMERS}/example/status"),
        ("GET", "/api/v1/changes"),
        ("POST", f"{CUSTOMERS}/example/snapshots"),
    ]
    for method, path in endpoints:
        response = client.request(method, path)
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"

    invalid_token = "incorrect-administrator-token"
    response = client.get(CUSTOMERS, headers={"Authorization": f"Bearer {invalid_token}"})
    assert response.status_code == 401
    assert invalid_token not in response.text


@pytest.mark.parametrize("invalid_id", ["", "UPPERCASE", "with_underscore", "x" * 64, "one\n"])
def test_invalid_customer_ids(client: TestClient, invalid_id: str) -> None:
    assert client.post(CUSTOMERS, json=customer_body(id=invalid_id)).status_code == 422


@pytest.mark.parametrize(
    "invalid_account", ["12345678901", "1234567890123", "１２３４５６７８９０１２", 123456789012]
)
def test_management_account_must_be_twelve_ascii_digits(
    client: TestClient, invalid_account: object
) -> None:
    response = client.post(
        CUSTOMERS, json=customer_body(expected_management_account_id=invalid_account)
    )
    assert response.status_code == 422


def test_registration_opens_first_generation_atomically(client: TestClient) -> None:
    body = customer_body(id="comm-it-test")
    response = client.post(CUSTOMERS, json=body)
    assert response.status_code == 201, response.text
    customer = response.json()
    assert {field: customer[field] for field in body} == body
    assert datetime.fromisoformat(customer["created_at"]).tzinfo == UTC

    generations = client.get(f"{CUSTOMERS}/{customer['id']}/generations").json()
    assert len(generations) == 1
    generation = generations[0]
    assert generation["status"] == "ACTIVE"
    assert generation["installer_stack_id"] is None
    assert generation["closed_at"] is None
    assert generation["opened_by_collection_started_at"] is None
    assert client.get(f"{CUSTOMERS}/{customer['id']}/status").json()["id"] == generation["id"]


def test_registration_rejects_unknown_fields(client: TestClient) -> None:
    response = client.post(CUSTOMERS, json=customer_body(extra="unknown"))
    assert response.status_code == 422


def test_missing_customer_or_generation_returns_404(client: TestClient) -> None:
    assert client.get(f"{CUSTOMERS}/missing").status_code == 404
    assert client.get(f"{CUSTOMERS}/missing/generations").status_code == 404
    assert client.get(f"{CUSTOMERS}/missing/status").status_code == 404
    assert client.get(f"{CUSTOMERS}/missing/generations/not-found").status_code == 404
    assert (
        client.post(
            f"{CUSTOMERS}/missing/generations/not-found/close",
            json={"reason": "Admin decision"},
        ).status_code
        == 404
    )


def test_close_targets_generation_and_records_reason(client: TestClient) -> None:
    customer = create_customer(client)
    generation = create_generation(client, customer["id"])
    url = f"{CUSTOMERS}/{customer['id']}/generations/{generation['id']}/close"
    result = client.post(url, json={"reason": "Confirmed uninstall"})
    assert result.status_code == 200, result.text
    closed = result.json()
    assert closed["status"] == "CLOSED"
    assert closed["closed_reason"] == "Confirmed uninstall"
    assert datetime.fromisoformat(closed["closed_at"]).tzinfo == UTC
    assert client.post(url, json={"reason": "Retry"}).json() == closed
    assert client.get(f"{CUSTOMERS}/{customer['id']}/status").status_code == 404


def test_terminal_close_requires_matching_bound_stack(client: TestClient) -> None:
    customer = create_customer(client)
    generation = create_generation(client, customer["id"])
    response = client.post(
        f"{CUSTOMERS}/{customer['id']}/generations/{generation['id']}/close",
        json={
            "reason": "Confirmed uninstall",
            "confirmed_terminal_uninstall": True,
            "installer_stack_id": "arn:aws:cloudformation:eu-west-1:012345678901:"
            "stack/AWSAccelerator-InstallerStack/one",
        },
    )
    assert response.status_code == 409
    assert "TERMINAL_UNINSTALL_UNBOUND" in response.json()["detail"]


def test_concurrent_duplicate_customer_registration_returns_conflict(client: TestClient) -> None:
    path = CUSTOMERS
    body = customer_body()
    ready = Barrier(2, timeout=10)

    def register() -> int:
        ready.wait()
        return client.post(path, json=body).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: register(), range(2))) == [201, 409]
