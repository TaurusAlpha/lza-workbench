"""Match AWS deployment assertions and grant registered workers customer access."""

from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import AwareDatetime, BaseModel
from sqlalchemy import select

from lza_registry.db import RegistrySession
from lza_registry.intake import (
    SnapshotConflictError,
    resolve_generation,
    stack_arn_matches_target,
    validate_collection_start,
)
from lza_registry.lifecycle import insert_customer
from lza_registry.models import Customer, WorkerCustomer
from lza_registry.schemas import CustomerCreate, ManagementAccountId, RegistryId, RequiredText
from lza_registry.workers import AuthenticatedWorker, db_time

router = APIRouter(prefix="/api/v1/worker")


class OnboardingRequest(BaseModel, extra="forbid"):
    management_account_id: ManagementAccountId
    home_region: RequiredText
    installer_stack_name: RequiredText
    installer_stack_id: RequiredText
    collection_started_at: AwareDatetime
    check_only: bool = False


class OnboardingResult(BaseModel):
    customer_id: RegistryId | None


@router.post("/onboard", operation_id="onboardCustomer")
def onboard(
    body: OnboardingRequest, session: RegistrySession, worker: AuthenticatedWorker
) -> OnboardingResult:
    if not stack_arn_matches_target(
        body.installer_stack_id,
        body.management_account_id,
        body.home_region,
        body.installer_stack_name,
    ):
        raise HTTPException(422, "Installer stack ARN does not match the asserted AWS target")
    try:
        started = validate_collection_start(body.collection_started_at, db_time(session))
    except SnapshotConflictError as exc:
        raise HTTPException(409, detail=f"{exc.code}: {exc.detail}") from None
    account_query = (
        select(Customer)
        .where(Customer.expected_management_account_id == body.management_account_id)
        .with_for_update()
    )
    customer = session.scalar(account_query)
    if customer is None:
        if body.check_only:
            return OnboardingResult(customer_id=None)
        customer = insert_customer(
            session,
            CustomerCreate(
                id=uuid4().hex,
                display_name=body.management_account_id,
                expected_management_account_id=body.management_account_id,
                expected_home_region=body.home_region,
                expected_installer_stack_name=body.installer_stack_name,
            ),
            installer_stack_id=body.installer_stack_id,
        )
        if customer is None:
            customer = session.scalars(account_query).one()

    link = session.get(WorkerCustomer, (worker.id, customer.id))
    if link and link.denied:
        raise HTTPException(403, "Worker access to this customer was blocked by an administrator")
    if (customer.expected_home_region, customer.expected_installer_stack_name) != (
        body.home_region,
        body.installer_stack_name,
    ):
        raise HTTPException(409, "Registered home region or installer name differs")
    try:
        resolve_generation(
            session,
            customer.id,
            started=started,
            stack_id=body.installer_stack_id,
            observed_at=started,
            check_only=body.check_only,
        )
    except SnapshotConflictError as exc:
        raise HTTPException(409, detail=f"{exc.code}: {exc.detail}") from None
    if not body.check_only:
        if link is None:
            session.add(WorkerCustomer(worker_id=worker.id, customer_id=customer.id))
        worker.last_seen_at = db_time(session)
        session.commit()
    return OnboardingResult(customer_id=customer.id)
