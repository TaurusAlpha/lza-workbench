"""Administrator endpoints for registry lifecycle, snapshots, status, and change feeds."""

from datetime import UTC, datetime
from itertools import groupby
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import AwareDatetime
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from lza_registry.auth import require_admin
from lza_registry.changes import ChangeSeverity, ChangesPage, derive_changes, load_snapshots
from lza_registry.db import RegistrySession
from lza_registry.models import Customer, Installation, InstallationStatus, Snapshot
from lza_registry.schemas import (
    CustomerCreate,
    CustomerResponse,
    InstallationCreate,
    InstallationResponse,
    RegistryError,
    RegistryId,
)
from lza_registry.snapshot_schema import ObservationOutcome, SnapshotAccepted, SnapshotIntake
from lza_registry.snapshot_view import InstallationDetail, InstallationListItem, installation_views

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


def _change_page(
    session: Session,
    *,
    limit: int,
    offset: int,
    installation_id: str | None = None,
    customer_id: str | None = None,
    severity: ChangeSeverity | None = None,
    since: datetime | None = None,
) -> ChangesPage:
    snapshots = load_snapshots(session, installation_id=installation_id, customer_id=customer_id)
    changes = [
        change
        for _, history in groupby(snapshots, key=lambda snapshot: snapshot.payload.installation_id)
        for change in derive_changes(history)
        if (severity is None or change.severity == severity)
        and (since is None or change.received_at >= since)
    ]
    changes.sort(
        key=lambda change: (change.received_at, change.current_snapshot_id, change.field),
        reverse=True,
    )
    return ChangesPage(items=changes[offset : offset + limit], total=len(changes))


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
    require_installation(session.get(Installation, installation_id))
    return _change_page(session, installation_id=installation_id, limit=limit, offset=offset)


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
    return _change_page(
        session,
        installation_id=installation_id,
        customer_id=customer_id,
        severity=severity,
        since=since,
        limit=limit,
        offset=offset,
    )


def snapshot_conflict(installation: Installation, body: SnapshotIntake) -> str | None:
    if installation.status == InstallationStatus.CLOSED:
        return "Installation is closed. Register a new installation under the same customer."
    expected_fields = (
        ("installation_id", installation.id, body.installation_id),
        ("customer_id", installation.customer_id, body.customer_id),
        (
            "management_account_id",
            installation.expected_management_account_id,
            body.management_account_id,
        ),
        ("home_region", installation.expected_home_region, body.home_region),
        (
            "installer_stack.name",
            installation.expected_installer_stack_name,
            body.installer_stack.name,
        ),
    )
    for field, expected, received in expected_fields:
        if expected != received:
            return f"{field} mismatch. Expected {expected!r}, received {received!r}."

    if (
        installation.installer_stack_id is not None
        and body.installer_stack.stack_id is not None
        and installation.installer_stack_id != body.installer_stack.stack_id
    ):
        return "Installer stack was recreated. Register a new installation under the same customer."
    return None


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
    installation = require_installation(
        session.get(Installation, installation_id, with_for_update=True)
    )
    if conflict := snapshot_conflict(installation, body):
        token = request.app.state.admin_token.decode("utf-8")
        raise HTTPException(status_code=409, detail=conflict.replace(token, "[redacted]"))

    if (
        installation.installer_stack_id is None
        and body.installer_stack.observation.outcome == ObservationOutcome.OBSERVED
    ):
        installation.installer_stack_id = body.installer_stack.stack_id
    snapshot = Snapshot(installation_id=installation.id, payload=body.model_dump(mode="json"))
    session.add(snapshot)
    session.commit()
    return SnapshotAccepted(received_at=snapshot.received_at)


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
