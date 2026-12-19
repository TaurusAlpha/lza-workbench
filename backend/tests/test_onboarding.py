"""Verify worker onboarding against the fresh PostgreSQL registry."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

from sqlalchemy import update
from test_jobs import REQUEST, WORKER, claim, register
from test_snapshots import snapshot_payload

from lza_registry.main import app
from lza_registry.models import Generation

PATH = "/api/v1/worker/onboard"
TARGET = {
    "collection_started_at": datetime.now(UTC).isoformat(),
    "management_account_id": "123456789012",
    "home_region": "eu-west-1",
    "installer_stack_name": "AWSAccelerator-InstallerStack",
    "installer_stack_id": (
        "arn:aws:cloudformation:eu-west-1:123456789012:stack/AWSAccelerator-InstallerStack/one"
    ),
}


def test_concurrent_workers_match_one_account(client):
    workers = [register(client), register(client)]
    assert client.post(PATH, json=TARGET).status_code == 401
    assert client.post(PATH, headers=workers[0][1], json=TARGET | {"check_only": True}).json() == {
        "customer_id": None,
    }
    assert client.get("/api/v1/customers").json() == []
    barrier = Barrier(2)

    def finish(worker):
        barrier.wait()
        response = client.post(PATH, json=TARGET, headers=worker[1])
        assert response.status_code == 200
        return response.json()["customer_id"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(finish, workers)
    assert first == second
    listing = client.get("/api/v1/customers").json()
    assert [entry["id"] for entry in listing] == [first]
    views = client.get(f"/api/v1/workers?customer_id={first}").json()
    assert {v["id"] for v in views} == {w[0] for w in workers}
    assert all(not v["ready_customer_ids"] for v in views)
    assert client.post(PATH, json=TARGET, headers=workers[0][1]).json()["customer_id"] == first
    assert len(client.get(f"/api/v1/customers/{first}/generations").json()) == 1
    assert (
        client.post(
            "/api/v1/customers",
            json={
                "id": "another-id",
                "display_name": "Another alias",
                "expected_management_account_id": TARGET["management_account_id"],
                "expected_home_region": TARGET["home_region"],
                "expected_installer_stack_name": TARGET["installer_stack_name"],
            },
        ).status_code
        == 409
    )


def test_existing_customer_mismatch_and_explicit_denial(client, worker_customer):
    worker, headers = register(client)
    link = f"/api/v1/workers/{worker}/customers/{worker_customer}"
    assert client.post(PATH, headers=headers, json=TARGET | {"check_only": True}).json() == {
        "customer_id": worker_customer,
    }
    view = client.delete(link).json()
    assert view["denied_customer_ids"] == [worker_customer]
    assert client.post(PATH, headers=headers, json=TARGET).status_code == 403
    assert client.put(link).status_code == 200
    assert client.post(PATH, headers=headers, json=TARGET).json()["customer_id"] == worker_customer
    assert (
        client.post(
            PATH,
            headers=headers,
            json=TARGET
            | {
                "installer_stack_id": TARGET["installer_stack_id"].removesuffix("one")
                + "different",
            },
        ).status_code
        == 409
    )
    assert (
        client.post(
            PATH,
            headers=headers,
            json=TARGET
            | {
                "home_region": "us-west-2",
                "installer_stack_id": TARGET["installer_stack_id"].replace(
                    "eu-west-1", "us-west-2"
                ),
            },
        ).status_code
        == 409
    )
    assert client.post(PATH, headers=headers, json=TARGET | {"profile": "local"}).status_code == 422
    assert client.post(f"/api/v1/workers/{worker}/revoke").status_code == 200
    assert client.post(PATH, headers=headers, json=TARGET).status_code == 401


def test_successor_onboarding_shares_closure_boundary(client, worker_customer):
    _, headers = register(client)
    first = client.post(PATH, headers=headers, json=TARGET)
    assert first.status_code == 200
    path = f"/api/v1/customers/{worker_customer}/generations"
    original = client.get(path).json()[0]["id"]
    customer_url = f"/api/v1/customers/{worker_customer}"
    target = client.get(customer_url).json()
    payload = snapshot_payload(target)
    payload["installer_stack"]["stack_id"] = TARGET["installer_stack_id"]
    assert client.post(f"{customer_url}/snapshots", json=payload).status_code == 201
    job = client.post(f"{customer_url}/jobs", json=REQUEST).json()
    assert client.post(f"{path}/{original}/close", json={"reason": "Reinstall"}).status_code == 200
    fresh = TARGET | {
        "collection_started_at": datetime.now(UTC).isoformat(),
        "installer_stack_id": TARGET["installer_stack_id"].removesuffix("one") + "two",
    }
    assert (
        client.post(PATH, headers=headers, json=fresh)
        .json()["detail"]
        .startswith("STALE_GENERATION")
    )
    with app.state.engine.begin() as connection:
        connection.execute(
            update(Generation)
            .where(Generation.id == original)
            .values(closed_at=datetime.now(UTC) - timedelta(minutes=6))
        )
    assert (
        client.post(PATH, headers=headers, json=TARGET)
        .json()["detail"]
        .startswith("CLOSED_GENERATION")
    )
    assert client.post(PATH, headers=headers, json=fresh | {"check_only": True}).status_code == 200
    assert len(client.get(path).json()) == 1
    assert client.post(PATH, headers=headers, json=fresh).json()["customer_id"] == worker_customer
    history = client.get(path).json()
    assert {item["status"] for item in history} == {"ACTIVE", "CLOSED"}
    assert next(item for item in history if item["status"] == "CLOSED")["id"] == original

    successor = next(item["id"] for item in history if item["status"] == "ACTIVE")
    assignment = claim(client, worker_customer, headers)
    assert assignment["job_id"] == job["id"]
    endpoint = f"{WORKER}/{job['id']}"
    lease = {"lease_token": assignment["lease_token"]}
    assert client.post(f"{endpoint}/heartbeat", headers=headers, json=lease).status_code == 200
    successor_payload = snapshot_payload(target, observed_at=datetime.now(UTC))
    successor_payload["installer_stack"]["stack_id"] = fresh["installer_stack_id"]
    upload = headers | {"X-Worker-Lease": lease["lease_token"]}
    assert client.post(f"{endpoint}/snapshot", headers=upload, json=successor_payload).status_code == 201
    assert client.post(f"{endpoint}/complete", headers=headers, json=lease | {"status": "succeeded"}).status_code == 200
    for generation in (original, successor):
        assert len(client.get(f"{path}/{generation}/snapshots").json()) == 1
