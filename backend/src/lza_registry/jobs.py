"""Customer publication queue and worker lease protocol."""

from datetime import timedelta
from secrets import compare_digest, token_urlsafe
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Header, HTTPException
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from lza_registry.db import RegistrySession
from lza_registry.intake import SnapshotConflictError, accept_snapshot
from lza_registry.models import Customer, Job, Snapshot, Worker
from lza_registry.schemas import RegistryId
from lza_registry.snapshot_schema import SnapshotAccepted, SnapshotIntake
from lza_registry.workers import (
    AuthenticatedWorker,
    JobType,
    authorized_customers,
    db_time,
    token_hash,
)

router = APIRouter()
LEASE = timedelta(seconds=60)
worker_router = APIRouter(prefix="/api/v1/worker/jobs")
type JobIdentifier = Annotated[str, Field(pattern=r"^[a-zA-Z0-9._:-]{1,128}$")]
type Failure = Literal["AWS_CONTEXT_MISMATCH", "INVALID_BINDING", "PUBLICATION_FAILED"]
ERRORS = {
    "AWS_CONTEXT_MISMATCH": "Check AWS authentication, management account and home region.",
    "INVALID_BINDING": "Check the local workspace binding and installer target.",
    "PUBLICATION_FAILED": "Status collection or publication failed. Check access and connectivity.",
}


class Enqueue(BaseModel, extra="forbid"):
    job_type: JobType
    idempotency_key: JobIdentifier


class JobView(BaseModel, from_attributes=True):
    id: str
    customer_id: RegistryId
    job_type: JobType
    status: Literal["queued", "claimed", "running", "succeeded", "failed", "interrupted"]
    created_at: AwareDatetime
    claimed_at: AwareDatetime | None
    completed_at: AwareDatetime | None
    lease_expires_at: AwareDatetime | None
    worker_id: str | None
    worker_label: str | None
    error_code: str | None
    error_summary: str | None
    result_summary: str | None


class Claim(BaseModel, extra="forbid"):
    protocol_version: Literal[1]
    workbench_version: JobIdentifier
    local_customer_ids: list[RegistryId]
    publish_customer_ids: list[RegistryId]
    supported_job_types: dict[JobType, int]


class Assignment(BaseModel):
    job_id: str
    customer_id: RegistryId
    job_type: JobType
    job_class: Literal["read_only"]
    job_schema_version: Literal[1]
    lease_token: str
    lease_expires_at: AwareDatetime
    expected_management_account_id: str
    expected_home_region: str
    expected_installer_stack_name: str


class Lease(BaseModel, extra="forbid"):
    lease_token: JobIdentifier


class Completion(Lease):
    status: Literal["succeeded", "failed"]
    error_code: Failure | None = None


def expire_jobs(session: Session) -> None:
    session.execute(
        update(Job)
        .where(
            Job.status.in_(("claimed", "running")), Job.lease_expires_at <= func.clock_timestamp()
        )
        .values(
            status="interrupted",
            completed_at=func.clock_timestamp(),
            error_code="LEASE_EXPIRED",
            error_summary="Worker lease expired.",
        )
    )


def customer_for_jobs(session: Session, customer_id: str) -> Customer:
    customer = session.get(Customer, customer_id)
    if customer is None:
        raise HTTPException(404, "Customer not found")
    return customer


@router.post("/customers/{customer_id}/jobs", operation_id="enqueueJob", response_model=JobView)
def enqueue(customer_id: RegistryId, body: Enqueue, session: RegistrySession) -> Job:
    expire_jobs(session)
    customer_for_jobs(session, customer_id)
    session.execute(
        insert(Job)
        .values(
            id=uuid4().hex,
            customer_id=customer_id,
            job_type=body.job_type,
            job_class="read_only",
            status="queued",
            idempotency_key=body.idempotency_key,
        )
        .on_conflict_do_nothing(index_elements=["customer_id", "idempotency_key"])
    )
    job = session.scalars(
        select(Job).where(
            Job.customer_id == customer_id, Job.idempotency_key == body.idempotency_key
        )
    ).one()
    session.commit()
    return job


@router.get("/customers/{customer_id}/jobs", operation_id="listJobs", response_model=list[JobView])
def list_jobs(customer_id: RegistryId, session: RegistrySession) -> list[Job]:
    expire_jobs(session)
    customer_for_jobs(session, customer_id)
    session.commit()
    return list(
        session.scalars(
            select(Job)
            .where(Job.customer_id == customer_id)
            .order_by(Job.created_at.desc(), Job.id.desc())
        )
    )


@router.get("/jobs/{job_id}", operation_id="getJob", response_model=JobView)
def get_job(job_id: RegistryId, session: RegistrySession) -> Job:
    expire_jobs(session)
    session.commit()
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    return job


@worker_router.post("/claim", operation_id="claimJob")
def claim(body: Claim, session: RegistrySession, worker: AuthenticatedWorker) -> Assignment | None:
    expire_jobs(session)
    worker.last_seen_at = db_time(session)
    worker.protocol_version = body.protocol_version
    worker.workbench_version = body.workbench_version
    worker.local_customer_ids = sorted(set(body.local_customer_ids))
    worker.local_publish_customer_ids = sorted(
        set(body.publish_customer_ids).intersection(body.local_customer_ids)
    )
    worker.supported_job_types = body.supported_job_types
    eligible = set(authorized_customers(session, worker)).intersection(
        worker.local_publish_customer_ids
    )
    if body.supported_job_types.get("status.publish") != 1 or not eligible:
        session.commit()
        return None
    job = session.scalar(
        select(Job)
        .where(
            Job.status == "queued", Job.customer_id.in_(eligible), Job.job_type == "status.publish"
        )
        .order_by(Job.created_at, Job.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if job is None:
        session.commit()
        return None
    customer = customer_for_jobs(session, job.customer_id)
    token = token_urlsafe(32)
    job.lease_token_hash = token_hash(token)
    job.worker_id = worker.id
    job.worker_label = worker.display_name
    job.status = "claimed"
    job.claimed_at = db_time(session)
    job.lease_expires_at = job.claimed_at + LEASE
    assignment = Assignment(
        job_id=job.id,
        customer_id=customer.id,
        job_type="status.publish",
        job_class="read_only",
        job_schema_version=1,
        lease_token=token,
        lease_expires_at=job.lease_expires_at,
        expected_management_account_id=customer.expected_management_account_id,
        expected_home_region=customer.expected_home_region,
        expected_installer_stack_name=customer.expected_installer_stack_name,
    )
    session.commit()
    return assignment


def owned_job(session: Session, job_id: str, lease_token: str, worker: Worker) -> Job:
    job = session.get(Job, job_id, with_for_update=True)
    if job is None:
        raise HTTPException(404, "Job not found")
    if job.worker_id != worker.id or job.customer_id not in authorized_customers(session, worker):
        raise HTTPException(403, "Worker is not authorized for this job")
    if not compare_digest(job.lease_token_hash or "", token_hash(lease_token)):
        raise HTTPException(409, "INVALID_LEASE")
    if job.status in ("claimed", "running") and (
        job.lease_expires_at is None or job.lease_expires_at <= db_time(session)
    ):
        job.status = "interrupted"
        job.completed_at = db_time(session)
        job.error_code = "LEASE_EXPIRED"
        job.error_summary = "Worker lease expired."
        session.commit()
    if job.status == "interrupted":
        raise HTTPException(409, job.error_code or "LEASE_EXPIRED")
    return job


@worker_router.post("/{job_id}/heartbeat", operation_id="heartbeatJob", response_model=JobView)
def heartbeat(
    job_id: RegistryId, body: Lease, session: RegistrySession, worker: AuthenticatedWorker
) -> Job:
    job = owned_job(session, job_id, body.lease_token, worker)
    worker.last_seen_at = db_time(session)
    if job.status not in ("claimed", "running"):
        raise HTTPException(409, "INVALID_TRANSITION")
    job.status = "running"
    job.lease_expires_at = db_time(session) + LEASE
    session.commit()
    return job


@worker_router.post("/{job_id}/complete", operation_id="completeJob", response_model=JobView)
def complete(
    job_id: RegistryId, body: Completion, session: RegistrySession, worker: AuthenticatedWorker
) -> Job:
    job = owned_job(session, job_id, body.lease_token, worker)
    worker.last_seen_at = db_time(session)
    if job.status == body.status and job.error_code == body.error_code:
        session.commit()
        return job
    if job.status != "running" or (body.status == "failed") != (body.error_code is not None):
        raise HTTPException(409, "INVALID_TRANSITION")
    if body.status == "succeeded" and job.snapshot_id is None:
        raise HTTPException(409, "SNAPSHOT_RECEIPT_REQUIRED")
    job.status = body.status
    job.error_code = body.error_code
    if body.error_code:
        job.error_summary = ERRORS[body.error_code]
    else:
        job.result_summary = "Snapshot accepted."
    job.completed_at = db_time(session)
    session.commit()
    return job


@worker_router.post("/{job_id}/snapshot", status_code=201, operation_id="publishWorkerSnapshot")
def publish_worker_snapshot(
    job_id: RegistryId,
    body: SnapshotIntake,
    session: RegistrySession,
    worker: AuthenticatedWorker,
    lease_token: Annotated[JobIdentifier, Header(alias="X-Worker-Lease")],
) -> SnapshotAccepted:
    job = owned_job(session, job_id, lease_token, worker)
    if job.status != "running" or job.job_type != "status.publish":
        raise HTTPException(409, "INVALID_TRANSITION")
    worker.last_seen_at = db_time(session)
    if job.snapshot_id is not None:
        snapshot = session.get(Snapshot, job.snapshot_id)
        assert snapshot is not None
        if snapshot.payload != body.model_dump(mode="json"):
            raise HTTPException(409, "SNAPSHOT_ALREADY_ACCEPTED")
        session.commit()
        return SnapshotAccepted(received_at=snapshot.received_at)
    try:
        snapshot = accept_snapshot(session, job.customer_id, body)
    except SnapshotConflictError as exc:
        raise HTTPException(409, detail=f"{exc.code}: {exc.detail}") from None
    if snapshot is None:
        raise HTTPException(404, "Customer not found")
    job.snapshot_id = snapshot.id
    session.commit()
    return SnapshotAccepted(received_at=snapshot.received_at)
