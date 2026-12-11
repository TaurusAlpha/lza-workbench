"""Customer and installation records persisted in PostgreSQL."""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, Enum, ForeignKey, String, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class InstallationStatus(StrEnum):
    ACTIVE = "ACTIVE"
    CLOSED = "CLOSED"


class Customer(Base):
    __tablename__ = "customer"

    id: Mapped[str] = mapped_column(String(63), primary_key=True)
    display_name: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Installation(Base):
    __tablename__ = "installation"
    __table_args__ = (
        CheckConstraint(
            "(status = 'CLOSED') = (closed_at IS NOT NULL)", name="ck_installation_closed_at"
        ),
    )

    id: Mapped[str] = mapped_column(String(63), primary_key=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customer.id"), index=True)
    expected_management_account_id: Mapped[str] = mapped_column(String(12))
    expected_home_region: Mapped[str] = mapped_column(Text)
    expected_installer_stack_name: Mapped[str] = mapped_column(Text)
    installer_stack_id: Mapped[str | None] = mapped_column(Text)
    status: Mapped[InstallationStatus] = mapped_column(
        Enum(InstallationStatus, native_enum=False, create_constraint=True),
        server_default=InstallationStatus.ACTIVE.value,
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
