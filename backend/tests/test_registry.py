"""Verify the registry API against a migrated PostgreSQL database."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from lza_registry.main import app

CUSTOMERS = "/api/v1/customers"
INSTALLATIONS = "/api/v1/installations"


def create_customer(client: TestClient) -> dict:
    result = client.post(CUSTOMERS, json={"id": uuid4().hex, "display_name": "Example Customer"})
    assert result.status_code == 201, result.text
    return result.json()


def installation_body(**fields: object) -> dict:
    return {
        "id": uuid4().hex,
        "expected_management_account_id": "012345678901",
        "expected_home_region": "eu-west-1",
        "expected_installer_stack_name": "AWSAccelerator-InstallerStack",
        **fields,
    }


def create_installation(client: TestClient, customer_id: str) -> dict:
    result = client.post(f"{CUSTOMERS}/{customer_id}/installations", json=installation_body())
    assert result.status_code == 201, result.text
    return result.json()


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
        ("POST", f"{CUSTOMERS}/example/installations"),
        ("GET", f"{CUSTOMERS}/example/installations"),
        ("GET", INSTALLATIONS),
        ("GET", f"{INSTALLATIONS}/one"),
        ("POST", f"{INSTALLATIONS}/one/close"),
        ("POST", f"{INSTALLATIONS}/one/snapshots"),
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
def test_invalid_ids(client: TestClient, invalid_id: str) -> None:
    customer = create_customer(client)
    assert (
        client.post(CUSTOMERS, json={"id": invalid_id, "display_name": "Example"}).status_code
        == 422
    )
    path = f"{CUSTOMERS}/{customer['id']}/installations"
    assert client.post(path, json=installation_body(id=invalid_id)).status_code == 422


@pytest.mark.parametrize(
    "invalid_account", ["12345678901", "1234567890123", "１２３４５６７８９０１２", 123456789012]
)
def test_management_account_must_be_twelve_ascii_digits(
    client: TestClient, invalid_account: object
) -> None:
    customer = create_customer(client)
    path = f"{CUSTOMERS}/{customer['id']}/installations"
    response = client.post(
        path, json=installation_body(expected_management_account_id=invalid_account)
    )
    assert response.status_code == 422


def test_registration_rejects_unknown_fields(client: TestClient) -> None:
    customer = create_customer(client)
    response = client.post(
        CUSTOMERS, json={"id": "unknown-field", "display_name": "Test", "extra": 1}
    )
    assert response.status_code == 422
    response = client.post(
        f"{CUSTOMERS}/{customer['id']}/installations", json=installation_body(status="CLOSED")
    )
    assert response.status_code == 422


def test_customer_lookup_uses_caller_id(client: TestClient) -> None:
    customer = {"id": "comm-it-test", "display_name": "Comm-IT Test"}
    assert client.post(CUSTOMERS, json=customer).status_code == 201
    stored = client.get(f"{CUSTOMERS}/comm-it-test").json()
    assert stored == {**customer, "created_at": stored["created_at"]}
    assert datetime.fromisoformat(stored["created_at"]).tzinfo == UTC
    assert stored in client.get(CUSTOMERS).json()


def test_missing_customer_or_installation_returns_404(client: TestClient) -> None:
    assert client.get(f"{CUSTOMERS}/missing").status_code == 404
    path = f"{CUSTOMERS}/missing/installations"
    assert client.get(path).status_code == 404
    assert client.post(path, json=installation_body()).status_code == 404
    assert client.get(f"{INSTALLATIONS}/missing").status_code == 404
    assert client.post(f"{INSTALLATIONS}/missing/close").status_code == 404


def test_close_preserves_installation_and_timestamp(client: TestClient) -> None:
    customer = create_customer(client)
    installation = create_installation(client, customer["id"])
    path = f"{INSTALLATIONS}/{installation['id']}"
    assert installation["installer_stack_id"] is None
    assert installation["expected_management_account_id"] == "012345678901"
    assert installation["status"] == "ACTIVE"
    assert installation["closed_at"] is None
    assert datetime.fromisoformat(installation["created_at"]).tzinfo == UTC

    response = client.post(f"{path}/close")
    assert response.status_code == 200
    closed = response.json()
    assert closed == {**installation, "status": "CLOSED", "closed_at": closed["closed_at"]}
    assert datetime.fromisoformat(closed["closed_at"]).tzinfo == UTC
    assert client.post(f"{path}/close").json() == closed
    detail = client.get(path).json()
    assert {field: detail[field] for field in closed} == closed
    assert (
        client.post(
            f"{CUSTOMERS}/{customer['id']}/installations",
            json=installation_body(id=installation["id"]),
        ).status_code
        == 409
    )


def test_customer_installation_list_includes_closed_and_excludes_other_customers(
    client: TestClient,
) -> None:
    customer = create_customer(client)
    other_customer = create_customer(client)
    active = create_installation(client, customer["id"])
    to_close = create_installation(client, customer["id"])
    create_installation(client, other_customer["id"])
    closed = client.post(f"{INSTALLATIONS}/{to_close['id']}/close").json()
    result = client.get(f"{CUSTOMERS}/{customer['id']}/installations")
    assert result.status_code == 200
    assert result.json() == sorted([active, closed], key=lambda record: record["id"])


@pytest.mark.parametrize("resource", ["customer", "installation"])
def test_concurrent_duplicate_registration_returns_conflict(
    client: TestClient, resource: str
) -> None:
    if resource == "installation":
        first_customer = create_customer(client)
        second_customer = create_customer(client)
        paths = [
            f"{CUSTOMERS}/{customer['id']}/installations"
            for customer in (first_customer, second_customer)
        ]
        body = installation_body()
    else:
        paths = [CUSTOMERS, CUSTOMERS]
        body = {"id": uuid4().hex, "display_name": "Duplicate"}

    ready = Barrier(2, timeout=10)

    def register(path: str) -> int:
        ready.wait()
        return client.post(path, json=body).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(register, paths)) == [201, 409]
