"""Store worker enrollment, scoped credentials, presence and customer assignments."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003_workers"
down_revision = "0002_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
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


def downgrade() -> None:
    op.drop_table("worker_customer")
    op.drop_table("worker")
