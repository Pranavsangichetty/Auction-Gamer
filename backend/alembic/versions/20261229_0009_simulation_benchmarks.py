"""simulation benchmark reports: combined reports over completed balanced batches

Adds simulation_benchmark_reports. A report only reads existing batches and runs; it stores
their ids and its own computed result. No existing table or row changes. Fully reversible.

Revision ID: 0009_simulation_benchmarks
Revises: 0008_simulation_batches
Create Date: 2026-12-29 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0009_simulation_benchmarks"
down_revision: str | None = "0008_simulation_batches"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "simulation_benchmark_reports",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("owner_user_id", sa.UUID(), nullable=False),
        sa.Column("batch_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("compatibility_sha256", sa.String(length=64), nullable=False),
        sa.Column("report", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("report_sha256", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["owner_user_id"],
            ["users.id"],
            name=op.f("fk_simulation_benchmark_reports_owner_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_simulation_benchmark_reports")),
    )
    op.create_index(
        "ix_simulation_benchmark_reports_owner_created",
        "simulation_benchmark_reports",
        ["owner_user_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_simulation_benchmark_reports_owner_created", table_name="simulation_benchmark_reports"
    )
    op.drop_table("simulation_benchmark_reports")
