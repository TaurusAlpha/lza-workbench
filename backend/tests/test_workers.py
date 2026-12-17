"""Exercise enrollment, idle presence and least-privilege worker job access."""

from sqlalchemy import func, update
from test_jobs import CLAIM, REQUEST, WORKER, poll_body, register
from test_snapshots import snapshot_payload

from lza_registry.main import app
from lza_registry.models import Worker


def test_enrollment_reuse_expiry_revoke_and_rotate(client):
    entry = client.post("/api/v1/workers", json={"display_name": "Laptop"}).json()
    key = entry["worker_id"]
    body = {"enrollment_token": entry["enrollment_token"]}
    with app.state.engine.begin() as conn:
        conn.execute(
            update(Worker).where(Worker.id == key).values(enrollment_expires_at=func.now())
        )
    assert client.post("/api/v1/worker/enroll", json=body).status_code == 401
    renewed = client.post(f"/api/v1/workers/{key}/enrollment").json()
    body["enrollment_token"] = renewed["enrollment_token"]
    accepted = client.post("/api/v1/worker/enroll", json=body)
    assert accepted.status_code == 200 and accepted.headers["cache-control"] == "no-store"
    secret = accepted.json()["credential"]
    headers = {"Authorization": f"Bearer {secret}"}
    assert accepted.json()["worker_id"] == key
    assert client.post("/api/v1/worker/enroll", json=body).status_code == 401
    assert client.post(f"/api/v1/workers/{key}/enrollment").status_code == 409
    listing = client.get("/api/v1/workers")
    assert secret not in listing.text and body["enrollment_token"] not in listing.text
    assert client.post(f"/api/v1/workers/{key}/revoke").json()["state"] == "revoked"
    assert (
        client.post(f"{WORKER}/claim", json=poll_body("test"), headers=headers).status_code == 401
    )
    fresh = client.post(f"/api/v1/workers/{key}/enrollment").json()
    result = client.post(
        "/api/v1/worker/enroll", json={"enrollment_token": fresh["enrollment_token"]}
    ).json()
    assert result["worker_id"] == key and result["credential"] != secret


def test_idle_presence_and_scope(client, worker_customer):
    customer = worker_customer
    key, headers = register(client)
    path = f"/api/v1/workers/{key}/customers/{customer}"
    jobs = f"/api/v1/customers/{customer}/jobs"
    body = poll_body(customer)
    assert client.get("/api/v1/workers", headers=headers).status_code == 401
    assert client.post(jobs, headers=headers, json=REQUEST).status_code == 401
    assert client.post(f"{WORKER}/claim", json=body).status_code == 401
    assert (
        client.post(f"{WORKER}/claim", headers=headers, json=body | {"worker_id": key}).status_code
        == 422
    )
    job = client.post(jobs, json=REQUEST).json()
    assert client.post(f"{WORKER}/claim", headers=headers, json=body).json() is None

    def presence():
        return next(w for w in client.get("/api/v1/workers").json() if w["id"] == key)

    seen = presence()
    assert seen["online"] and seen["last_seen_at"]
    assert seen["supported_job_types"] == CLAIM["supported_job_types"]
    assert seen["local_customer_ids"] == [customer] and not seen["ready_customer_ids"]
    with app.state.engine.begin() as conn:
        conn.execute(update(Worker).where(Worker.id == key).values(last_seen_at=None))
    assert not client.put(path).json()["online"]
    assert (
        client.post(
            f"{WORKER}/claim",
            headers=headers,
            json=body
            | {
                "publish_customer_ids": [],
            },
        ).json()
        is None
    )
    assert not presence()["ready_customer_ids"]
    assignment = client.post(f"{WORKER}/claim", headers=headers, json=body).json()
    assert assignment["job_id"] == job["id"] and presence()["ready_customer_ids"] == [customer]
    endpoint = f"{WORKER}/{job['id']}"
    lease = {"lease_token": assignment["lease_token"]}
    _, stranger = register(client, customer)
    assert client.post(f"{endpoint}/heartbeat", headers=stranger, json=lease).status_code == 403
    assert client.post(f"{endpoint}/heartbeat", headers=headers, json=lease).status_code == 200

    target = client.get(f"/api/v1/customers/{customer}").json()
    payload = snapshot_payload(target)
    scoped = headers | {"X-Worker-Lease": lease["lease_token"]}
    assert (
        client.post(
            f"/api/v1/customers/{customer}/snapshots", headers=headers, json=payload
        ).status_code
        == 401
    )
    assert (
        client.post(
            f"{endpoint}/snapshot", headers=scoped, json=payload | {"customer_id": "other"}
        ).status_code
        == 409
    )
    assert client.post(f"{endpoint}/snapshot", headers=scoped, json=payload).status_code == 201
    assert client.delete(path).status_code == 200
    assert client.post(f"{endpoint}/snapshot", headers=scoped, json=payload).status_code == 403
    assert client.get(f"/api/v1/jobs/{job['id']}").json()["status"] == "interrupted"
