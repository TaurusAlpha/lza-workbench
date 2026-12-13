"""Create the customer and installation tables."""

import sqlalchemy as sa
from alembic import op

revision = "0001_registry"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "customer",
        sa.Column("id", sa.String(63), primary_key=True),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_table(
        "installation",
        sa.Column("id", sa.String(63), primary_key=True),
        sa.Column("customer_id", sa.String(63), sa.ForeignKey("customer.id"), nullable=False),
        sa.Column("expected_management_account_id", sa.String(12), nullable=False),
        sa.Column("expected_home_region", sa.Text(), nullable=False),
        sa.Column("expected_installer_stack_name", sa.Text(), nullable=False),
        sa.Column("installer_stack_id", sa.Text()),
        sa.Column(
            "status",
            sa.Enum(
                "ACTIVE",
                "CLOSED",
                name="installationstatus",
                native_enum=False,
                create_constraint=True,
            ),
            server_default="ACTIVE",
            nullable=False,
        ),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "(status = 'CLOSED') = (closed_at IS NOT NULL)", name="ck_installation_closed_at"
        ),
    )
    op.create_index("ix_installation_customer_id", "installation", ["customer_id"])


def downgrade() -> None:
    op.drop_table("installation")
    op.drop_table("customer")
