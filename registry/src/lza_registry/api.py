"""Administrator endpoints for customer and installation registration and lifecycle."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from lza_registry.auth import require_admin
from lza_registry.db import RegistrySession
from lza_registry.models import Customer, Installation, InstallationStatus
from lza_registry.schemas import (
    CustomerCreate,
    CustomerResponse,
    InstallationCreate,
    InstallationResponse,
    RegistryError,
    RegistryId,
)

router = APIRouter(
    prefix="/api/v1",
    dependencies=[Depends(require_admin)],
    responses={401: {"model": RegistryError}},
)

not_found = {404: {"model": RegistryError}}
duplicate = {409: {"model": RegistryError}}


def require_customer(session: Session, customer_id: str) -> Customer:
    customer = session.get(Customer, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return customer


def require_installation(installation: Installation | None) -> Installation:
    if installation is None:
        raise HTTPException(status_code=404, detail="Installation not found")
    return installation


@router.post(
    "/customers",
    operation_id="registerCustomer",
    status_code=201,
    response_model=CustomerResponse,
    responses=duplicate,
)
def register_customer(body: CustomerCreate, session: RegistrySession) -> Customer:
    statement = (
        insert(Customer)
        .values(**body.model_dump())
        .on_conflict_do_nothing(index_elements=[Customer.id])
        .returning(Customer)
    )
    customer = session.scalars(statement).one_or_none()
    if customer is None:
        raise HTTPException(status_code=409, detail="Customer ID already exists")
    session.commit()
    return customer


@router.get("/customers", operation_id="listCustomers", response_model=list[CustomerResponse])
def list_customers(session: RegistrySession) -> list[Customer]:
    return list(session.scalars(select(Customer).order_by(Customer.id)))


@router.get(
    "/customers/{id}",
    operation_id="getCustomer",
    response_model=CustomerResponse,
    responses=not_found,
)
def get_customer(id: RegistryId, session: RegistrySession) -> Customer:
    return require_customer(session, id)


@router.post(
    "/customers/{customer_id}/installations",
    operation_id="registerInstallation",
    status_code=201,
    response_model=InstallationResponse,
    responses=not_found | duplicate,
)
def register_installation(
    customer_id: RegistryId, body: InstallationCreate, session: RegistrySession
) -> Installation:
    require_customer(session, customer_id)
    statement = (
        insert(Installation)
        .values(customer_id=customer_id, **body.model_dump())
        .on_conflict_do_nothing(index_elements=[Installation.id])
        .returning(Installation)
    )
    installation = session.scalars(statement).one_or_none()
    if installation is None:
        raise HTTPException(status_code=409, detail="Installation ID already exists")
    session.commit()
    return installation


@router.get(
    "/customers/{customer_id}/installations",
    operation_id="listCustomerInstallations",
    response_model=list[InstallationResponse],
    responses=not_found,
)
def list_customer_installations(
    customer_id: RegistryId, session: RegistrySession
) -> list[Installation]:
    require_customer(session, customer_id)
    statement = (
        select(Installation)
        .where(Installation.customer_id == customer_id)
        .order_by(Installation.id)
    )
    return list(session.scalars(statement))


@router.get(
    "/installations/{installation_id}",
    operation_id="getInstallation",
    response_model=InstallationResponse,
    responses=not_found,
)
def get_installation(installation_id: RegistryId, session: RegistrySession) -> Installation:
    return require_installation(session.get(Installation, installation_id))


@router.post(
    "/installations/{installation_id}/close",
    operation_id="closeInstallation",
    response_model=InstallationResponse,
    responses=not_found,
)
def close_installation(installation_id: RegistryId, session: RegistrySession) -> Installation:
    installation = require_installation(
        session.get(Installation, installation_id, with_for_update=True)
    )
    if installation.status == InstallationStatus.ACTIVE:
        installation.status = InstallationStatus.CLOSED
        installation.closed_at = datetime.now(UTC)
    session.commit()
    return installation
