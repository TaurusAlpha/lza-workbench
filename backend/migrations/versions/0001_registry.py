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


def downgrade() -> None:
    op.drop_table("snapshot")
    op.drop_index("uq_generation_one_active_per_customer", table_name="generation")
    op.drop_index("ix_generation_customer_id", table_name="generation")
    op.drop_table("generation")
    op.drop_table("customer")
