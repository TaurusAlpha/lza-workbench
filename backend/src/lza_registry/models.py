"""Customer, generation, job, and snapshot records persisted in PostgreSQL."""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Identity,
    Index,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class GenerationStatus(StrEnum):
    ACTIVE = "ACTIVE"
    CLOSED = "CLOSED"


class Customer(Base):
    __tablename__ = "customer"

    id: Mapped[str] = mapped_column(String(63), primary_key=True)
    display_name: Mapped[str] = mapped_column(Text)
    expected_management_account_id: Mapped[str] = mapped_column(String(12), unique=True)
    expected_home_region: Mapped[str] = mapped_column(Text)
    expected_installer_stack_name: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Generation(Base):
    __tablename__ = "generation"
    __table_args__ = (
        CheckConstraint(
            "(status = 'CLOSED') = (closed_at IS NOT NULL)", name="ck_generation_closed_at"
        ),
        Index(
            "uq_generation_one_active_per_customer",
            "customer_id",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(63), primary_key=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customer.id"), index=True)
    installer_stack_id: Mapped[str | None] = mapped_column(Text)
    status: Mapped[GenerationStatus] = mapped_column(
        Enum(GenerationStatus, native_enum=False, create_constraint=True),
        server_default=GenerationStatus.ACTIVE.value,
    )
    opened_by_collection_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Snapshot(Base):
    __tablename__ = "snapshot"
    __table_args__ = (Index("ix_snapshot_generation_id", "generation_id", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    generation_id: Mapped[str] = mapped_column(ForeignKey("generation.id"))
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    payload: Mapped[dict] = mapped_column(JSONB)


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        Index("uq_job_request", "customer_id", "idempotency_key", unique=True),
        Index("ix_job_queue", "status", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(), primary_key=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customer.id"))
    snapshot_id: Mapped[int | None] = mapped_column(ForeignKey("snapshot.id"), unique=True)
    job_type: Mapped[str]
    job_class: Mapped[str]
    status: Mapped[str]
    idempotency_key: Mapped[str]
    lease_token_hash: Mapped[str | None]
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    worker_id: Mapped[str | None]
    worker_label: Mapped[str | None]
    error_code: Mapped[str | None]
    error_summary: Mapped[str | None]
    result_summary: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Worker(Base):
    __tablename__ = "worker"

    id: Mapped[str] = mapped_column(String(63), primary_key=True)
    display_name: Mapped[str]
    enrollment_hash: Mapped[str | None] = mapped_column(unique=True)
    enrollment_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    credential_hash: Mapped[str | None] = mapped_column(unique=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    workbench_version: Mapped[str | None]
    protocol_version: Mapped[int | None]
    supported_job_types: Mapped[dict | None] = mapped_column(JSONB)
    local_customer_ids: Mapped[list | None] = mapped_column(JSONB)
    local_publish_customer_ids: Mapped[list | None] = mapped_column(JSONB)


class WorkerCustomer(Base):
    __tablename__ = "worker_customer"

    worker_id: Mapped[str] = mapped_column(ForeignKey("worker.id"), primary_key=True)
    customer_id: Mapped[str] = mapped_column(
        ForeignKey("customer.id"), primary_key=True, index=True
    )

    denied: Mapped[bool] = mapped_column(server_default=text("false"))


class Administrator(Base):
    __tablename__ = "administrator"
    __table_args__ = (CheckConstraint("id = 1", name="single_administrator"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    username: Mapped[str]
    password_hash: Mapped[str]
    failed_attempts: Mapped[int] = mapped_column(server_default="0")
    window_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WebSession(Base):
    __tablename__ = "web_session"

    credential_hash: Mapped[str] = mapped_column(primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
