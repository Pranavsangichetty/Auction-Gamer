"""simulation batches: bounded seeded batches of simulation runs

Adds simulation_batches (one row per batch, unique per owner and idempotency key) and two
nullable columns on simulation_runs linking a run to its batch. Single runs keep both columns
null. No existing row changes. Fully reversible.

Revision ID: 0008_simulation_batches
Revises: 0007_simulation_runs
Create Date: 2026-12-29 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0008_simulation_batches"
down_revision: str | None = "0007_simulation_runs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "simulation_batches",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("owner_user_id", sa.UUID(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=64), nullable=False),
        sa.Column("request_sha256", sa.String(length=64), nullable=False),
        sa.Column("season_year", sa.SmallInteger(), nullable=False),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("seeds", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("requested_runs", sa.SmallInteger(), nullable=False),
        sa.Column("completed_runs", sa.SmallInteger(), nullable=False),
        sa.Column("failed_runs", sa.SmallInteger(), nullable=False),
        sa.Column("failures", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("aggregate", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('RUNNING', 'COMPLETED', 'PARTIAL', 'FAILED')",
            name=op.f("ck_simulation_batches_status"),
        ),
        sa.CheckConstraint(
            "completed_runs + failed_runs <= requested_runs",
            name=op.f("ck_simulation_batches_counts"),
        ),
        sa.ForeignKeyConstraint(
            ["owner_user_id"],
            ["users.id"],
            name=op.f("fk_simulation_batches_owner_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_simulation_batches")),
        sa.UniqueConstraint(
            "owner_user_id", "idempotency_key", name="uq_simulation_batches_owner_key"
        ),
    )
    op.add_column("simulation_runs", sa.Column("batch_id", sa.UUID(), nullable=True))
    op.add_column("simulation_runs", sa.Column("batch_index", sa.SmallInteger(), nullable=True))
    op.create_foreign_key(
        op.f("fk_simulation_runs_batch_id_simulation_batches"),
        "simulation_runs",
        "simulation_batches",
        ["batch_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_unique_constraint(
        "uq_simulation_runs_batch_slot", "simulation_runs", ["batch_id", "batch_index"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_simulation_runs_batch_slot", "simulation_runs", type_="unique")
    op.drop_constraint(
        op.f("fk_simulation_runs_batch_id_simulation_batches"),
        "simulation_runs",
        type_="foreignkey",
    )
    op.drop_column("simulation_runs", "batch_index")
    op.drop_column("simulation_runs", "batch_id")
    op.drop_table("simulation_batches")
