"""Administrator worker management and scoped worker authentication."""

from datetime import datetime, timedelta
from hashlib import sha256
from secrets import token_urlsafe
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from lza_registry.db import RegistrySession
from lza_registry.models import Customer, Job, Worker, WorkerCustomer
from lza_registry.schemas import RegistryId

admin_router = APIRouter()
router = APIRouter(prefix="/api/v1/worker")
worker_bearer = HTTPBearer(auto_error=False, scheme_name="RegistryWorker")
type JobType = Literal["status.publish"]


def db_time(session: Session) -> datetime:
    return session.execute(select(func.clock_timestamp())).scalar_one()


def token_hash(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def authenticate_worker(
    session: RegistrySession,
    credential: Annotated[HTTPAuthorizationCredentials | None, Depends(worker_bearer)],
) -> Worker:
    worker = None
    if credential and credential.credentials.startswith("lzw_"):
        worker = session.scalar(
            select(Worker)
            .where(
                Worker.credential_hash == token_hash(credential.credentials),
                Worker.revoked_at.is_(None),
            )
            .with_for_update()
        )
    if worker is None:
        raise HTTPException(
            401, "Worker authentication required", headers={"WWW-Authenticate": "Bearer"}
        )
    return worker


AuthenticatedWorker = Annotated[Worker, Depends(authenticate_worker)]


class WorkerCreate(BaseModel, extra="forbid"):
    display_name: Annotated[
        str, StringConstraints(min_length=1, max_length=80, strip_whitespace=True)
    ]


class Enrollment(BaseModel):
    worker_id: RegistryId
    enrollment_token: str
    expires_at: AwareDatetime


class Redeem(BaseModel, extra="forbid"):
    enrollment_token: Annotated[str, Field(pattern=r"^lze_[A-Za-z0-9_-]{43}$")]


class WorkerCredential(BaseModel):
    worker_id: RegistryId
    credential: str


class WorkerView(BaseModel):
    id: RegistryId
    display_name: str
    state: Literal["pending", "registered", "revoked"]
    online: bool
    last_seen_at: AwareDatetime | None
    protocol_version: int | None
    workbench_version: str | None
    supported_job_types: dict[JobType, int]
    local_customer_ids: list[RegistryId]
    authorized_customer_ids: list[RegistryId]
    denied_customer_ids: list[RegistryId]
    ready_customer_ids: list[RegistryId]
    authorized_job_types: list[JobType]
    revoked_at: AwareDatetime | None


def authorized_customers(session: Session, worker: Worker) -> list[str]:
    return list(
        session.scalars(
            select(WorkerCustomer.customer_id)
            .where(WorkerCustomer.worker_id == worker.id, WorkerCustomer.denied.is_(False))
            .order_by(WorkerCustomer.customer_id)
        )
    )


def worker_view(session: Session, worker: Worker) -> WorkerView:
    assigned = authorized_customers(session, worker)
    state = (
        "revoked" if worker.revoked_at else ("registered" if worker.credential_hash else "pending")
    )
    supported = worker.supported_job_types or {}
    ready = set(worker.local_publish_customer_ids or [])
    return WorkerView(
        id=worker.id,
        display_name=worker.display_name,
        state=state,
        online=bool(
            state == "registered"
            and worker.last_seen_at
            and db_time(session) - worker.last_seen_at < timedelta(seconds=60)
        ),
        last_seen_at=worker.last_seen_at,
        protocol_version=worker.protocol_version,
        workbench_version=worker.workbench_version,
        supported_job_types=supported,
        local_customer_ids=worker.local_customer_ids or [],
        authorized_customer_ids=assigned,
        denied_customer_ids=list(
            session.scalars(
                select(WorkerCustomer.customer_id)
                .where(WorkerCustomer.worker_id == worker.id, WorkerCustomer.denied.is_(True))
                .order_by(WorkerCustomer.customer_id)
            )
        ),
        ready_customer_ids=sorted(ready.intersection(assigned))
        if supported.get("status.publish") == 1
        else [],
        authorized_job_types=["status.publish"],
        revoked_at=worker.revoked_at,
    )


@admin_router.get("/workers", operation_id="listWorkers")
def list_workers(
    session: RegistrySession, customer_id: RegistryId | None = None
) -> list[WorkerView]:
    query = select(Worker).order_by(Worker.display_name, Worker.id)
    if customer_id is not None:
        query = query.join(WorkerCustomer).where(
            WorkerCustomer.customer_id == customer_id, WorkerCustomer.denied.is_(False)
        )
    return [worker_view(session, worker) for worker in session.scalars(query)]


def locked_worker(session: Session, worker_id: str) -> Worker:
    worker = session.get(Worker, worker_id, with_for_update=True)
    if worker is None:
        raise HTTPException(404, "Worker not found")
    return worker


def interrupt_worker_jobs(session: Session, worker: Worker, customer_id: str | None = None) -> None:
    query = update(Job).where(Job.worker_id == worker.id, Job.status.in_(("claimed", "running")))
    if customer_id is not None:
        query = query.where(Job.customer_id == customer_id)
    session.execute(
        query.values(
            status="interrupted",
            completed_at=func.clock_timestamp(),
            error_code="WORKER_ACCESS_REMOVED",
            error_summary="Worker access was removed.",
        )
    )


def issue_enrollment(session: Session, worker: Worker, response: Response) -> Enrollment:
    token = "lze_" + token_urlsafe(32)
    expires = db_time(session) + timedelta(minutes=15)
    worker.enrollment_hash = token_hash(token)
    worker.enrollment_expires_at = expires
    session.commit()
    response.headers["Cache-Control"] = "no-store"
    return Enrollment(worker_id=worker.id, enrollment_token=token, expires_at=expires)


@admin_router.post("/workers", status_code=201, operation_id="createWorker")
def create_worker(body: WorkerCreate, session: RegistrySession, response: Response) -> Enrollment:
    worker = Worker(id=uuid4().hex, display_name=body.display_name)
    session.add(worker)
    return issue_enrollment(session, worker, response)


@admin_router.post("/workers/{worker_id}/enrollment", operation_id="renewWorkerEnrollment")
def renew_enrollment(
    worker_id: RegistryId, session: RegistrySession, response: Response
) -> Enrollment:
    worker = locked_worker(session, worker_id)
    if worker.credential_hash:
        raise HTTPException(409, "Revoke the current credential before re-enrollment")
    return issue_enrollment(session, worker, response)


@admin_router.post("/workers/{worker_id}/revoke", operation_id="revokeWorker")
def revoke_worker(worker_id: RegistryId, session: RegistrySession) -> WorkerView:
    worker = locked_worker(session, worker_id)
    worker.credential_hash = worker.enrollment_hash = worker.enrollment_expires_at = None
    worker.revoked_at = db_time(session)
    interrupt_worker_jobs(session, worker)
    result = worker_view(session, worker)
    session.commit()
    return result


@admin_router.put(
    "/workers/{worker_id}/customers/{customer_id}", operation_id="assignWorkerCustomer"
)
def assign_customer(
    worker_id: RegistryId, customer_id: RegistryId, session: RegistrySession
) -> WorkerView:
    worker = locked_worker(session, worker_id)
    if session.get(Customer, customer_id) is None:
        raise HTTPException(404, "Customer not found")
    link = session.get(WorkerCustomer, (worker_id, customer_id))
    if link is None:
        session.add(WorkerCustomer(worker_id=worker_id, customer_id=customer_id))
    else:
        link.denied = False
    result = worker_view(session, worker)
    session.commit()
    return result


@admin_router.delete(
    "/workers/{worker_id}/customers/{customer_id}", operation_id="unassignWorkerCustomer"
)
def unassign_customer(
    worker_id: RegistryId, customer_id: RegistryId, session: RegistrySession
) -> WorkerView:
    worker = locked_worker(session, worker_id)
    link = session.get(WorkerCustomer, (worker_id, customer_id))
    if session.get(Customer, customer_id) is None:
        raise HTTPException(404, "Customer not found")
    if link is None:
        session.add(WorkerCustomer(worker_id=worker_id, customer_id=customer_id, denied=True))
    else:
        link.denied = True
    interrupt_worker_jobs(session, worker, customer_id)
    result = worker_view(session, worker)
    session.commit()
    return result


@router.post("/enroll", operation_id="enrollWorker")
def enroll(body: Redeem, session: RegistrySession, response: Response) -> WorkerCredential:
    worker = session.scalar(
        select(Worker)
        .where(Worker.enrollment_hash == token_hash(body.enrollment_token))
        .with_for_update()
    )
    if (
        worker is None
        or worker.enrollment_expires_at is None
        or worker.enrollment_expires_at <= db_time(session)
    ):
        raise HTTPException(401, "Invalid or expired enrollment token")
    secret = "lzw_" + token_urlsafe(32)
    worker.credential_hash = token_hash(secret)
    worker.enrollment_hash = worker.enrollment_expires_at = None
    worker.revoked_at = worker.last_seen_at = None
    worker.protocol_version = worker.workbench_version = None
    worker.supported_job_types = worker.local_customer_ids = worker.local_publish_customer_ids = (
        None
    )
    session.commit()
    response.headers["Cache-Control"] = "no-store"
    return WorkerCredential(worker_id=worker.id, credential=secret)
