"""Persist and query registry customer and installation lifecycle records."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from lza_registry.models import Customer, Installation, InstallationStatus
from lza_registry.schemas import CustomerCreate, InstallationCreate


def find_customer(session: Session, customer_id: str) -> Customer | None:
    return session.get(Customer, customer_id)


def find_installation(session: Session, installation_id: str) -> Installation | None:
    return session.get(Installation, installation_id)


def register_customer(session: Session, body: CustomerCreate) -> Customer | None:
    statement = (
        insert(Customer)
        .values(**body.model_dump())
        .on_conflict_do_nothing(index_elements=[Customer.id])
        .returning(Customer)
    )
    customer = session.scalars(statement).one_or_none()
    if customer is not None:
        session.commit()
    return customer


def list_customers(session: Session) -> list[Customer]:
    return list(session.scalars(select(Customer).order_by(Customer.id)))


def register_installation(
    session: Session, customer_id: str, body: InstallationCreate
) -> Installation | None:
    statement = (
        insert(Installation)
        .values(customer_id=customer_id, **body.model_dump())
        .on_conflict_do_nothing(index_elements=[Installation.id])
        .returning(Installation)
    )
    installation = session.scalars(statement).one_or_none()
    if installation is not None:
        session.commit()
    return installation


def list_customer_installations(session: Session, customer_id: str) -> list[Installation]:
    statement = (
        select(Installation)
        .where(Installation.customer_id == customer_id)
        .order_by(Installation.id)
    )
    return list(session.scalars(statement))


def close_installation(session: Session, installation_id: str) -> Installation | None:
    installation = session.get(Installation, installation_id, with_for_update=True)
    if installation is None:
        return None
    if installation.status == InstallationStatus.ACTIVE:
        installation.status = InstallationStatus.CLOSED
        installation.closed_at = datetime.now(UTC)
    session.commit()
    return installation
