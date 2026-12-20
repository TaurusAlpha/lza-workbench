"""Create the greenfield customer-centric registry schema."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001_registry"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "customer",
        sa.Column("id", sa.String(63), primary_key=True),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("expected_management_account_id", sa.String(12), nullable=False, unique=True),
        sa.Column("expected_home_region", sa.Text(), nullable=False),
        sa.Column("expected_installer_stack_name", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_table(
        "generation",
        sa.Column("id", sa.String(63), primary_key=True),
        sa.Column("customer_id", sa.String(63), sa.ForeignKey("customer.id"), nullable=False),
        sa.Column("installer_stack_id", sa.Text()),
        sa.Column(
            "status",
            sa.Enum(
                "ACTIVE",
                "CLOSED",
                name="generationstatus",
                native_enum=False,
                create_constraint=True,
            ),
            server_default="ACTIVE",
            nullable=False,
        ),
        sa.Column("opened_by_collection_started_at", sa.DateTime(timezone=True)),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.Column("closed_reason", sa.Text()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "(status = 'CLOSED') = (closed_at IS NOT NULL)", name="ck_generation_closed_at"
        ),
    )
    op.create_index("ix_generation_customer_id", "generation", ["customer_id"])
    op.create_index(
        "uq_generation_one_active_per_customer",
        "generation",
        ["customer_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )
    op.create_table(
        "snapshot",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("generation_id", sa.String(63), sa.ForeignKey("generation.id"), nullable=False),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.clock_timestamp(),
            nullable=False,
        ),
        sa.Column("payload", JSONB(), nullable=False),
    )
    op.create_index("ix_snapshot_generation_id", "snapshot", ["generation_id", "id"])
    op.create_table(
        "jobs",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("customer_id", sa.String(63), sa.ForeignKey("customer.id"), nullable=False),
        sa.Column("snapshot_id", sa.BigInteger(), sa.ForeignKey("snapshot.id"), unique=True),
        sa.Column("job_type", sa.String(), nullable=False),
        sa.Column("job_class", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("idempotency_key", sa.String(), nullable=False),
        sa.Column("lease_token_hash", sa.String()),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("worker_id", sa.String()),
        sa.Column("worker_label", sa.String()),
        sa.Column("error_code", sa.String()),
        sa.Column("error_summary", sa.String()),
        sa.Column("result_summary", sa.String()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.clock_timestamp(),
            nullable=False,
        ),
        sa.Column("claimed_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("uq_job_request", "jobs", ["customer_id", "idempotency_key"], unique=True)
    op.create_index("ix_job_queue", "jobs", ["status", "created_at"])
    op.create_table(
        "worker",
        sa.Column("id", sa.String(63), primary_key=True),
        sa.Column("display_name", sa.String(), nullable=False),
        sa.Column("enrollment_hash", sa.String(), unique=True),
        sa.Column("enrollment_expires_at", sa.DateTime(timezone=True)),
        sa.Column("credential_hash", sa.String(), unique=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("last_seen_at", sa.DateTime(timezone=True)),
        sa.Column("workbench_version", sa.String()),
        sa.Column("protocol_version", sa.Integer()),
        sa.Column("supported_job_types", JSONB()),
        sa.Column("local_customer_ids", JSONB()),
        sa.Column("local_publish_customer_ids", JSONB()),
    )
    op.create_table(
        "worker_customer",
        sa.Column("worker_id", sa.String(63), sa.ForeignKey("worker.id"), primary_key=True),
        sa.Column("customer_id", sa.String(63), sa.ForeignKey("customer.id"), primary_key=True),
        sa.Column("denied", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_worker_customer_customer_id", "worker_customer", ["customer_id"])


    op.create_table(
        "administrator",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("username", sa.String(), nullable=False),
        sa.Column("password_hash", sa.String(), nullable=False),
        sa.Column("failed_attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("window_started_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("id = 1", name="single_administrator"),
    )
    op.create_table(
        "web_session",
        sa.Column("credential_hash", sa.String(), primary_key=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("web_session")
    op.drop_table("administrator")
    op.drop_table("worker_customer")
    op.drop_table("worker")
    op.drop_table("jobs")
    op.drop_table("snapshot")
    op.drop_index("uq_generation_one_active_per_customer", table_name="generation")
    op.drop_index("ix_generation_customer_id", table_name="generation")
    op.drop_table("generation")
    op.drop_table("customer")
