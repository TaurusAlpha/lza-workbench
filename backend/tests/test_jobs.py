"""Exercise publication jobs against an isolated PostgreSQL registry."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import func, update

from lza_registry.main import app
from lza_registry.models import Job

WORKER = "/api/v1/worker/jobs"
CLAIM = {
    "worker_id": "test-worker",
    "worker_label": "Test worker",
    "protocol_version": 1,
    "workbench_version": "0.46.0",
    "allowed_job_types": ["status.publish"],
    "supported_job_types": {"status.publish": 1},
}
REQUEST = {"job_type": "status.publish", "idempotency_key": "test"}


@pytest.fixture
def customer(client):
    key = uuid4().hex
    response = client.post("/api/v1/customers", json={
        "id": key, "display_name": "Worker test",
        "expected_management_account_id": "123456789012",
        "expected_home_region": "eu-west-1",
        "expected_installer_stack_name": "AWSAccelerator-InstallerStack",
    })
    assert response.status_code == 201
    return key


def claim(client, customer, **options):
    response = client.post(f"{WORKER}/claim", json={**CLAIM, "customer_ids": [customer], **options})
    assert response.status_code == 200
    return response.json()


def test_enqueue_and_concurrent_claim(client, customer):
    path = f"/api/v1/customers/{customer}/jobs"
    for extra in ({"job_type": "installer.deploy"}, {"command": "ignored"}):
        assert client.post(path, json=REQUEST | extra).status_code == 422
    assert client.post(path, json=REQUEST, headers={"Authorization": "Bearer bad"}).status_code == 401
    barrier = Barrier(2)

    def enqueue(_):
        barrier.wait()
        return client.post(path, json=REQUEST).json()

    def compete(_):
        barrier.wait()
        return claim(client, customer)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(enqueue, range(2))
        assert first == second and first["status"] == "queued"
        assert claim(client, "other") is None
        assert claim(client, customer, supported_job_types={"status.publish": 2}) is None
        results = list(pool.map(compete, range(2)))
    assert results.count(None) == 1
    assignment = next(item for item in results if item)
    assert assignment["job_id"] == first["id"]
    assert assignment["expected_home_region"] == "eu-west-1"
    jobs = client.get(path).json()
    assert len(jobs) == 1 and jobs[0]["status"] == "claimed"
    assert "lease_token" not in str(jobs)


@pytest.mark.parametrize("failure", [None, "AWS_CONTEXT_MISMATCH"])
def test_lease_and_completion(client, customer, failure):
    path = f"/api/v1/customers/{customer}/jobs"
    job = client.post(path, json=REQUEST).json()
    assignment = claim(client, customer)
    worker = f"{WORKER}/{job['id']}"
    lease = {"lease_token": assignment["lease_token"]}
    result = lease | ({"status": "failed", "error_code": failure} if failure else {"status": "succeeded"})
    assert client.post(f"{worker}/complete", json=result).status_code == 409
    for action, body in (("heartbeat", lease), ("complete", result)):
        assert client.post(f"{worker}/{action}", json=body | {"lease_token": "bad"}).status_code == 409
    running = client.post(f"{worker}/heartbeat", json=lease).json()
    assert running["status"] == "running"
    assert running["lease_expires_at"] > assignment["lease_expires_at"]
    invalid = client.post(f"{worker}/complete", json=result | {"error_summary": "/secret"})
    assert invalid.status_code == 422
    assert "/secret" not in invalid.text and lease["lease_token"] not in invalid.text
    done = client.post(f"{worker}/complete", json=result).json()
    assert done["status"] == result["status"] and done["error_code"] == failure
    assert client.post(f"{worker}/complete", json=result).json() == done
    assert client.post(f"{worker}/heartbeat", json=lease).status_code == 409
    assert client.post(path, json=REQUEST).json() == done
    conflict = {"status": "succeeded"} if failure else {"status": "failed", "error_code": "INVALID_BINDING"}
    assert client.post(f"{worker}/complete", json=lease | conflict).status_code == 409


@pytest.mark.parametrize("first", ["heartbeat", "complete", "detail"])
def test_expired_lease(client, customer, first):
    job = client.post(f"/api/v1/customers/{customer}/jobs", json=REQUEST).json()
    lease = {"lease_token": claim(client, customer)["lease_token"]}
    worker = f"{WORKER}/{job['id']}"
    detail = f"/api/v1/jobs/{job['id']}"
    if first != "detail":
        assert client.post(f"{worker}/heartbeat", json=lease).status_code == 200
    with app.state.engine.begin() as connection:
        connection.execute(update(Job).where(Job.id == job["id"]).values(lease_expires_at=func.now()))
    if first == "detail":
        assert client.get(detail).json()["status"] == "interrupted"
    actions = {"heartbeat": lease, "complete": lease | {"status": "succeeded"}}
    for action in sorted(actions, key=lambda a: a != first):
        response = client.post(f"{worker}/{action}", json=actions[action])
        assert response.status_code == 409 and response.json()["detail"] == "LEASE_EXPIRED"
    assert client.get(detail).json()["status"] == "interrupted"
    assert claim(client, customer) is None
