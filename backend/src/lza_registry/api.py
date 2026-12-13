"""Administrator endpoints for registry lifecycle, snapshots, status, and change feeds."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import AwareDatetime
from sqlalchemy.orm import Session

from lza_registry import lifecycle
from lza_registry.auth import require_admin
from lza_registry.changes import ChangeSeverity, ChangesPage, read_changes_page
from lza_registry.db import RegistrySession
from lza_registry.intake import SnapshotConflictError, accept_snapshot
from lza_registry.models import Customer, Installation, InstallationStatus
from lza_registry.schemas import (
    CustomerCreate,
    CustomerResponse,
    InstallationCreate,
    InstallationResponse,
    RegistryError,
    RegistryId,
)
from lza_registry.snapshot_schema import SnapshotAccepted, SnapshotIntake
from lza_registry.snapshot_view import InstallationDetail, InstallationListItem, installation_views

router = APIRouter(
    prefix="/api/v1",
    dependencies=[Depends(require_admin)],
    responses={401: {"model": RegistryError}},
)

not_found = {404: {"model": RegistryError}}
duplicate = {409: {"model": RegistryError}}


def require_customer(session: Session, customer_id: str) -> Customer:
    customer = lifecycle.find_customer(session, customer_id)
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
    customer = lifecycle.register_customer(session, body)
    if customer is None:
        raise HTTPException(status_code=409, detail="Customer ID already exists")
    return customer


@router.get("/customers", operation_id="listCustomers", response_model=list[CustomerResponse])
def list_customers(session: RegistrySession) -> list[Customer]:
    return lifecycle.list_customers(session)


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
    installation = lifecycle.register_installation(session, customer_id, body)
    if installation is None:
        raise HTTPException(status_code=409, detail="Installation ID already exists")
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
    return lifecycle.list_customer_installations(session, customer_id)


@router.get(
    "/installations",
    operation_id="listInstallations",
    response_model=list[InstallationListItem],
)
def list_installations(
    request: Request,
    session: RegistrySession,
    customer_id: RegistryId | None = None,
    status: InstallationStatus | None = None,
) -> list[InstallationListItem]:
    return [
        InstallationListItem(
            id=installation.id,
            customer_id=installation.customer_id,
            status=installation.status,
            expected_management_account_id=installation.expected_management_account_id,
            expected_home_region=installation.expected_home_region,
            **freshness.model_dump(),
        )
        for installation, freshness in installation_views(
            session,
            request.app.state.stale_after,
            customer_id=customer_id,
            status=status,
        )
    ]


@router.get(
    "/installations/{installation_id}",
    operation_id="getInstallation",
    response_model=InstallationDetail,
    responses=not_found,
)
def get_installation(
    installation_id: RegistryId,
    request: Request,
    session: RegistrySession,
) -> InstallationDetail:
    views = installation_views(
        session, request.app.state.stale_after, installation_id=installation_id
    )
    if not views:
        raise HTTPException(status_code=404, detail="Installation not found")
    installation, freshness = views[0]
    return InstallationDetail(
        **InstallationResponse.model_validate(installation).model_dump(), **freshness.model_dump()
    )


@router.get(
    "/installations/{installation_id}/changes",
    operation_id="list_installation_changes",
    responses=not_found,
)
def list_installation_changes(
    installation_id: RegistryId,
    session: RegistrySession,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ChangesPage:
    require_installation(lifecycle.find_installation(session, installation_id))
    return read_changes_page(session, installation_id=installation_id, limit=limit, offset=offset)


@router.get("/changes", operation_id="list_changes")
def list_changes(
    session: RegistrySession,
    customer_id: RegistryId | None = None,
    installation_id: RegistryId | None = None,
    severity: ChangeSeverity | None = None,
    since: AwareDatetime | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ChangesPage:
    return read_changes_page(
        session,
        installation_id=installation_id,
        customer_id=customer_id,
        severity=severity,
        since=since,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/installations/{installation_id}/snapshots",
    operation_id="publishSnapshot",
    status_code=201,
    response_model=SnapshotAccepted,
    responses=not_found | {409: {"model": RegistryError}, 422: {"model": RegistryError}},
)
def publish_snapshot(
    installation_id: RegistryId,
    body: SnapshotIntake,
    request: Request,
    session: RegistrySession,
) -> SnapshotAccepted:
    try:
        snapshot = accept_snapshot(session, installation_id, body)
    except SnapshotConflictError as exc:
        token = request.app.state.admin_token.decode("utf-8")
        raise HTTPException(status_code=409, detail=str(exc).replace(token, "[redacted]")) from None

    if snapshot is None:
        raise HTTPException(status_code=404, detail="Installation not found")
    return SnapshotAccepted(received_at=snapshot.received_at)


@router.post(
    "/installations/{installation_id}/close",
    operation_id="closeInstallation",
    response_model=InstallationResponse,
    responses=not_found,
)
def close_installation(installation_id: RegistryId, session: RegistrySession) -> Installation:
    return require_installation(lifecycle.close_installation(session, installation_id))
