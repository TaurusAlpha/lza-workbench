"""Persist and query registry customer and generation lifecycle records."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from lza_registry.models import Customer, Generation, GenerationStatus
from lza_registry.schemas import CustomerCreate


def find_customer(session: Session, customer_id: str) -> Customer | None:
    return session.get(Customer, customer_id)


def insert_customer(
    session: Session, body: CustomerCreate, *, installer_stack_id: str | None = None
) -> Customer | None:
    """Insert customer and initial generation together inside the caller's transaction."""
    customer_values = body.model_dump()
    customer_id = customer_values.pop("id")
    statement = (
        insert(Customer)
        .values(id=customer_id, **customer_values)
        .on_conflict_do_nothing()
        .returning(Customer)
    )
    customer = session.scalars(statement).one_or_none()
    if customer is None:
        return None
    session.flush()
    generation = Generation(
        id=f"g-{uuid4().hex}",
        customer_id=customer_id,
        status=GenerationStatus.ACTIVE,
        installer_stack_id=installer_stack_id,
    )
    session.add(generation)
    return customer


def register_customer(session: Session, body: CustomerCreate) -> Customer | None:
    customer = insert_customer(session, body)
    session.commit()
    return customer


def list_customers(session: Session) -> list[Customer]:
    return list(session.scalars(select(Customer).order_by(Customer.id)))


def list_customer_generations(session: Session, customer_id: str) -> list[Generation]:
    statement = (
        select(Generation)
        .where(Generation.customer_id == customer_id)
        .order_by(Generation.created_at, Generation.id)
    )
    return list(session.scalars(statement))


def close_generation(
    session: Session,
    customer_id: str,
    generation_id: str,
    *,
    reason: str,
    confirmed_terminal_uninstall: bool,
    installer_stack_id: str | None,
) -> Generation | None:
    customer = session.get(Customer, customer_id, with_for_update=True)
    if customer is None:
        return None
    generation = session.get(Generation, generation_id, with_for_update=True)
    if generation is None or generation.customer_id != customer_id:
        return None
    if generation.status == GenerationStatus.CLOSED:
        return generation
    if confirmed_terminal_uninstall:
        if generation.installer_stack_id is None:
            raise LifecycleConflictError(
                "TERMINAL_UNINSTALL_UNBOUND",
                "Terminal uninstall requires a bound active generation.",
            )
        if installer_stack_id != generation.installer_stack_id:
            raise LifecycleConflictError(
                "TERMINAL_UNINSTALL_STACK_MISMATCH",
                "Terminal uninstall stack ID does not match the active generation.",
            )
    generation.status = GenerationStatus.CLOSED
    generation.closed_at = datetime.now(UTC)
    generation.closed_reason = reason
    session.commit()
    return generation


class LifecycleConflictError(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
