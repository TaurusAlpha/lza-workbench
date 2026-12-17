"""Match AWS deployment assertions and grant registered workers customer access."""

from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from lza_registry.db import RegistrySession
from lza_registry.intake import stack_arn_matches_target
from lza_registry.lifecycle import insert_customer
from lza_registry.models import Customer, Generation, GenerationStatus, WorkerCustomer
from lza_registry.schemas import CustomerCreate, ManagementAccountId, RegistryId, RequiredText
from lza_registry.workers import AuthenticatedWorker, db_time

router = APIRouter(prefix="/api/v1/worker")


class OnboardingRequest(BaseModel, extra="forbid"):
    management_account_id: ManagementAccountId
    home_region: RequiredText
    installer_stack_name: RequiredText
    installer_stack_id: RequiredText
    check_only: bool = False


class OnboardingResult(BaseModel):
    customer_id: RegistryId | None


def verify_target(session: Session, customer: Customer, body: OnboardingRequest) -> Generation:
    if (customer.expected_home_region, customer.expected_installer_stack_name) != (
        body.home_region,
        body.installer_stack_name,
    ):
        raise HTTPException(409, "Registered home region or installer name differs")
    active = None
    for generation in session.scalars(
        select(Generation).where(Generation.customer_id == customer.id)
    ):
        if generation.status == GenerationStatus.ACTIVE:
            active = generation
        elif generation.installer_stack_id == body.installer_stack_id:
            raise HTTPException(409, "Installer belongs to a closed generation")
    if active is None:
        raise HTTPException(
            409, "No active generation. Ask the administrator to review the deployment."
        )
    if active.installer_stack_id not in (None, body.installer_stack_id):
        raise HTTPException(409, "Registered installer stack ID differs")
    return active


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
    active = verify_target(session, customer, body)
    if not body.check_only:
        active.installer_stack_id = body.installer_stack_id
        if link is None:
            session.add(WorkerCustomer(worker_id=worker.id, customer_id=customer.id))
        worker.last_seen_at = db_time(session)
        session.commit()
    return OnboardingResult(customer_id=customer.id)
