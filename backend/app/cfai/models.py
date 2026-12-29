"""Explainable record of every CFAI decision. Private to the server: never sent to clients.

One row per AI seat per lot version. The unique key makes a second evaluation of the same
state fail in the database, so concurrent coordinators cannot double-decide or double-bid.
"""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class CfaiDecision(Base):
    __tablename__ = "cfai_decisions"
    __table_args__ = (
        UniqueConstraint("participant_id", "lot_id", "lot_version", name="uq_cfai_decisions_state"),
        CheckConstraint("action IN ('BID', 'PASS')", name="action"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    auction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("auctions.id", ondelete="CASCADE"), nullable=False
    )
    lot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("auction_lots.id", ondelete="CASCADE"), nullable=False
    )
    participant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("auction_participants.id", ondelete="CASCADE"),
        nullable=False,
    )
    lot_version: Mapped[int] = mapped_column(BigInteger, nullable=False)
    profile_code: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(8), nullable=False)
    amount_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    max_justified_bid_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    valuation_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reason_codes: Mapped[list] = mapped_column(JSONB, nullable=False)
    details: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # ACCEPTED or the validator's rejection code; None for a PASS.
    bid_outcome: Mapped[str | None] = mapped_column(String(40), nullable=True)
    bid_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("auction_bids.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
