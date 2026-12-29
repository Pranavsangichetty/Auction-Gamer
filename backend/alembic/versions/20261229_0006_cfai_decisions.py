"""cfai decisions: private explainable record of AI bidding decisions

Adds one table, cfai_decisions, with a unique key per AI seat, lot and lot version so the same
state can never be decided or bid on twice. No existing table or row changes. Fully reversible.

Revision ID: 0006_cfai_decisions
Revises: 0005_realtime_hardening
Create Date: 2026-12-29 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0006_cfai_decisions"
down_revision: str | None = "0005_realtime_hardening"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "cfai_decisions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("auction_id", sa.UUID(), nullable=False),
        sa.Column("lot_id", sa.UUID(), nullable=False),
        sa.Column("participant_id", sa.UUID(), nullable=False),
        sa.Column("lot_version", sa.BigInteger(), nullable=False),
        sa.Column("profile_code", sa.String(length=64), nullable=False),
        sa.Column("action", sa.String(length=8), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=True),
        sa.Column("max_justified_bid_paise", sa.BigInteger(), nullable=False),
        sa.Column("valuation_paise", sa.BigInteger(), nullable=False),
        sa.Column("reason_codes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("bid_outcome", sa.String(length=40), nullable=True),
        sa.Column("bid_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("action IN ('BID', 'PASS')", name=op.f("ck_cfai_decisions_action")),
        sa.ForeignKeyConstraint(
            ["auction_id"],
            ["auctions.id"],
            name=op.f("fk_cfai_decisions_auction_id_auctions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["bid_id"],
            ["auction_bids.id"],
            name=op.f("fk_cfai_decisions_bid_id_auction_bids"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["lot_id"],
            ["auction_lots.id"],
            name=op.f("fk_cfai_decisions_lot_id_auction_lots"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["participant_id"],
            ["auction_participants.id"],
            name=op.f("fk_cfai_decisions_participant_id_auction_participants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cfai_decisions")),
        sa.UniqueConstraint(
            "participant_id", "lot_id", "lot_version", name="uq_cfai_decisions_state"
        ),
    )


def downgrade() -> None:
    op.drop_table("cfai_decisions")
