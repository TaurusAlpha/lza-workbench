"""Administrator endpoints for registry lifecycle, jobs, snapshots, status, and change feeds."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import AwareDatetime
from sqlalchemy import select
from sqlalchemy.orm import Session

from lza_registry import jobs, lifecycle, workers
from lza_registry.auth import require_admin
from lza_registry.changes import ChangeSeverity, ChangesPage, read_changes_page
from lza_registry.db import RegistrySession
from lza_registry.intake import SnapshotConflictError, accept_snapshot
from lza_registry.models import Customer, Generation, GenerationStatus, Snapshot
from lza_registry.schemas import (
    CustomerCreate,
    CustomerResponse,
    GenerationClose,
    GenerationResponse,
    RegistryError,
    RegistryId,
    SnapshotHistoryResponse,
)
from lza_registry.snapshot_schema import SnapshotAccepted, SnapshotIntake
from lza_registry.snapshot_view import GenerationDetail, generation_view

router = APIRouter(
    prefix="/api/v1",
    dependencies=[Depends(require_admin)],
    responses={401: {"model": RegistryError}},
)

router.include_router(jobs.router)
router.include_router(workers.admin_router)

not_found = {404: {"model": RegistryError}}
duplicate = {409: {"model": RegistryError}}


def require_customer(session: Session, customer_id: str) -> Customer:
    customer = lifecycle.find_customer(session, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return customer


@router.get(
    "/customers/{customer_id}/generations/{generation_id}/snapshots",
    operation_id="listGenerationSnapshots",
    responses=not_found,
)
def list_generation_snapshots(
    customer_id: RegistryId,
    generation_id: RegistryId,
    session: RegistrySession,
) -> list[SnapshotHistoryResponse]:
    require_customer(session, customer_id)
    generation = session.get(Generation, generation_id)
    if generation is None or generation.customer_id != customer_id:
        raise HTTPException(status_code=404, detail="Generation not found")
    return [
        SnapshotHistoryResponse(
            id=snapshot.id,
            received_at=snapshot.received_at,
            payload=snapshot.payload,
        )
        for snapshot in session.scalars(
            select(Snapshot).where(Snapshot.generation_id == generation_id).order_by(Snapshot.id)
        )
    ]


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
        raise HTTPException(status_code=409, detail="Customer ID or management account already exists")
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


@router.get(
    "/customers/{customer_id}/generations",
    operation_id="listCustomerGenerations",
    response_model=list[GenerationResponse],
    responses=not_found,
)
def list_customer_generations(
    customer_id: RegistryId, session: RegistrySession
) -> list[Generation]:
    require_customer(session, customer_id)
    return lifecycle.list_customer_generations(session, customer_id)


@router.get(
    "/customers/{customer_id}/status",
    operation_id="getCustomerStatus",
    responses=not_found,
)
def get_customer_status(
    customer_id: RegistryId,
    request: Request,
    session: RegistrySession,
) -> GenerationDetail:
    require_customer(session, customer_id)
    active = session.scalar(
        select(Generation).where(
            Generation.customer_id == customer_id,
            Generation.status == GenerationStatus.ACTIVE,
        )
    )
    if active is None:
        raise HTTPException(status_code=404, detail="No active generation")
    view = generation_view(session, active.id, request.app.state.stale_after)
    assert view is not None
    return view


@router.get(
    "/customers/{customer_id}/generations/{generation_id}",
    operation_id="getGeneration",
    response_model=GenerationDetail,
    responses=not_found,
)
def get_generation(
    customer_id: RegistryId,
    generation_id: RegistryId,
    request: Request,
    session: RegistrySession,
) -> GenerationDetail:
    require_customer(session, customer_id)
    view = generation_view(session, generation_id, request.app.state.stale_after)
    if view is None or view.customer_id != customer_id:
        raise HTTPException(status_code=404, detail="Generation not found")
    return view


@router.get("/changes", operation_id="listChanges")
def list_changes(
    session: RegistrySession,
    customer_id: RegistryId | None = None,
    generation_id: RegistryId | None = None,
    severity: ChangeSeverity | None = None,
    since: AwareDatetime | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ChangesPage:
    return read_changes_page(
        session,
        generation_id=generation_id,
        customer_id=customer_id,
        severity=severity,
        since=since,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/customers/{customer_id}/snapshots",
    operation_id="publishCustomerSnapshot",
    status_code=201,
    response_model=SnapshotAccepted,
    responses=not_found | {409: {"model": RegistryError}, 422: {"model": RegistryError}},
)
def publish_customer_snapshot(
    customer_id: RegistryId,
    body: SnapshotIntake,
    session: RegistrySession,
) -> SnapshotAccepted:
    try:
        snapshot = accept_snapshot(session, customer_id, body)
    except SnapshotConflictError as exc:
        raise HTTPException(status_code=409, detail=f"{exc.code}: {exc.detail}") from None
    if snapshot is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    session.commit()
    return SnapshotAccepted(received_at=snapshot.received_at)


@router.post(
    "/customers/{customer_id}/generations/{generation_id}/close",
    operation_id="closeGeneration",
    response_model=GenerationResponse,
    responses=not_found | duplicate,
)
def close_generation(
    customer_id: RegistryId,
    generation_id: RegistryId,
    body: GenerationClose,
    session: RegistrySession,
) -> Generation:
    require_customer(session, customer_id)
    try:
        generation = lifecycle.close_generation(
            session,
            customer_id,
            generation_id,
            reason=body.reason,
            confirmed_terminal_uninstall=body.confirmed_terminal_uninstall,
            installer_stack_id=body.installer_stack_id,
        )
    except lifecycle.LifecycleConflictError as exc:
        raise HTTPException(status_code=409, detail=f"{exc.code}: {exc.detail}") from None
    if generation is None:
        raise HTTPException(status_code=404, detail="Generation not found")
    return generation


@router.get(
    "/customers/{customer_id}/generations/{generation_id}/changes",
    operation_id="listGenerationChanges",
    responses=not_found,
)
def list_generation_changes(
    customer_id: RegistryId,
    generation_id: RegistryId,
    session: RegistrySession,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ChangesPage:
    generation = session.get(Generation, generation_id)
    if generation is None or generation.customer_id != customer_id:
        raise HTTPException(status_code=404, detail="Generation not found")
    return read_changes_page(
        session,
        generation_id=generation_id,
        limit=limit,
        offset=offset,
    )
