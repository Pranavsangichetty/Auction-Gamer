"""simulation runs: AI Auction Simulation Laboratory results

Adds one table, simulation_runs, owned by a user. It references no auction table, so a
simulation cannot touch real seats, bids, events or results. Fully reversible.

Revision ID: 0007_simulation_runs
Revises: 0006_cfai_decisions
Create Date: 2026-12-29 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0007_simulation_runs"
down_revision: str | None = "0006_cfai_decisions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "simulation_runs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("owner_user_id", sa.UUID(), nullable=False),
        sa.Column("season_year", sa.SmallInteger(), nullable=False),
        sa.Column("seed", sa.BigInteger(), nullable=False),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("summary", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("results", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("result_sha256", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["owner_user_id"],
            ["users.id"],
            name=op.f("fk_simulation_runs_owner_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_simulation_runs")),
    )
    op.create_index(
        "ix_simulation_runs_owner_created", "simulation_runs", ["owner_user_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_simulation_runs_owner_created", table_name="simulation_runs")
    op.drop_table("simulation_runs")
