"""Add the customer publication queue."""

import sqlalchemy as sa
from alembic import op

revision = "0002_jobs"
down_revision = "0001_registry"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "jobs",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("customer_id", sa.String(63), sa.ForeignKey("customer.id"), nullable=False),
        sa.Column("generation_id", sa.String(63), sa.ForeignKey("generation.id")),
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
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.clock_timestamp(), nullable=False),
        sa.Column("claimed_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("uq_job_request", "jobs", ["customer_id", "idempotency_key"], unique=True)
    op.create_index("ix_job_queue", "jobs", ["status", "created_at"])


def downgrade() -> None:
    op.drop_table("jobs")
