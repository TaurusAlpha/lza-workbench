"""Add append-only installation snapshot storage."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002_snapshot"
down_revision = "0001_registry"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "snapshot",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "installation_id", sa.String(63), sa.ForeignKey("installation.id"), nullable=False
        ),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.clock_timestamp(),
            nullable=False,
        ),
        sa.Column("payload", JSONB(), nullable=False),
    )
    op.create_index("ix_snapshot_installation_id", "snapshot", ["installation_id", "id"])


def downgrade() -> None:
    op.drop_table("snapshot")
