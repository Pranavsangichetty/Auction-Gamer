"""Auction engine persistence.

Reuses franchises, players, seasons and player_auction_records from Phase 2 by foreign key;
nothing is duplicated. All money is BIGINT paise. Accepted bids are append-only (a database
trigger blocks UPDATE and DELETE).

Season isolation is enforced by composite foreign keys, not by application code alone: an
auction's ruleset and historical event carry its season, every participant and balance names a
franchise_seasons record of that season, every lot uses a player_auction_records row of the
auction's own event and bids, results and squad entries must agree with their lot and seat.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

AUCTION_STATUSES = (
    "CREATED",
    "CONFIGURING",
    "READY",
    "RUNNING",
    "PLAYER_PRESENTED",
    "BIDDING_OPEN",
    "SOLD",
    "UNSOLD",
    "PAUSED",
    "COMPLETED",
    "CANCELLED",
)
LOT_STATUSES = ("QUEUED", "PRESENTED", "BIDDING", "SOLD", "UNSOLD", "WITHDRAWN")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _fk(target: str, nullable: bool = False, **kw):
    return mapped_column(
        UUID(as_uuid=True), ForeignKey(target, ondelete="RESTRICT", **kw), nullable=nullable
    )


def _cfk(cols: list[str], target: str, refcols: list[str], name: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        cols, [f"{target}.{c}" for c in refcols], name=name, ondelete="RESTRICT"
    )


def _ts(nullable: bool = True):
    if nullable:
        return mapped_column(DateTime(timezone=True), nullable=True)
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class AuctionRuleset(Base):
    __tablename__ = "auction_rulesets"
    __table_args__ = (
        UniqueConstraint("code", "version", name="uq_auction_rulesets_code_version"),
        UniqueConstraint("id", "season_year", name="uq_auction_rulesets_id_season"),
        CheckConstraint(
            "verification_status IN ('VERIFIED', 'PARTIALLY_VERIFIED', 'UNVERIFIED')",
            name="verification_status_valid",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    season_year: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("seasons.year", ondelete="RESTRICT"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    definition: Mapped[dict] = mapped_column(JSONB, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    verification_status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="UNVERIFIED"
    )
    historical_eligible: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = _ts(nullable=False)


class Auction(Base):
    __tablename__ = "auctions"
    __table_args__ = (
        CheckConstraint(_in("status", AUCTION_STATUSES), name="status_valid"),
        CheckConstraint(
            "paused_from IS NULL OR " + _in("paused_from", AUCTION_STATUSES),
            name="paused_from_valid",
        ),
        CheckConstraint("(status = 'PAUSED') = (paused_from IS NOT NULL)", name="paused_from_set"),
        CheckConstraint("rule_mode IN ('HISTORICAL', 'SIMULATION')", name="rule_mode_valid"),
        CheckConstraint("event_sequence >= 0 AND version >= 0", name="counters_nonneg"),
        CheckConstraint(
            "mode IS NULL OR mode IN ('SOLO', 'HYBRID', 'MULTIPLAYER')", name="mode_valid"
        ),
        Index("ix_auctions_status_created", "status", "created_at"),
        Index("ix_auctions_host", "host_user_id"),
        Index("ix_auctions_season", "season_year"),
        UniqueConstraint("id", "season_year", name="uq_auctions_id_season"),
        UniqueConstraint("id", "historical_event_id", name="uq_auctions_id_event"),
        _cfk(
            ["ruleset_id", "season_year"],
            "auction_rulesets",
            ["id", "season_year"],
            "fk_auctions_ruleset_same_season",
        ),
        _cfk(
            ["historical_event_id", "season_year"],
            "historical_auction_events",
            ["id", "season_year"],
            "fk_auctions_event_same_season",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    season_year: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("seasons.year", ondelete="RESTRICT"), nullable=False
    )
    historical_event_id: Mapped[uuid.UUID] = _fk("historical_auction_events.id")
    ruleset_id: Mapped[uuid.UUID] = _fk("auction_rulesets.id")
    rule_mode: Mapped[str] = mapped_column(String(12), nullable=False)
    assumption_preset: Mapped[str | None] = mapped_column(String(64), nullable=True)
    effective_rules: Mapped[dict] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="CREATED")
    paused_from: Mapped[str | None] = mapped_column(String(20), nullable=True)
    mode: Mapped[str | None] = mapped_column(String(12), nullable=True)
    host_user_id: Mapped[uuid.UUID] = _fk("users.id")
    join_code: Mapped[str] = mapped_column(String(16), nullable=False)
    current_lot_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "auction_lots.id",
            ondelete="RESTRICT",
            use_alter=True,
            name="fk_auctions_current_lot_id_auction_lots",
        ),
        nullable=True,
    )
    current_round: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="1")
    event_sequence: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    version: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    created_at: Mapped[datetime] = _ts(nullable=False)
    locked_at: Mapped[datetime | None] = _ts()
    started_at: Mapped[datetime | None] = _ts()
    ended_at: Mapped[datetime | None] = _ts()


class AuctionParticipant(Base):
    __tablename__ = "auction_participants"
    __table_args__ = (
        UniqueConstraint("auction_id", "seat_number", name="uq_auction_participants_seat"),
        UniqueConstraint("auction_id", "franchise_id", name="uq_auction_participants_franchise"),
        CheckConstraint("seat_number BETWEEN 1 AND 10", name="seat_range"),
        CheckConstraint("participant_type IN ('HUMAN', 'AI')", name="type_valid"),
        CheckConstraint(
            "(participant_type = 'HUMAN' AND user_id IS NOT NULL) OR "
            "(participant_type = 'AI' AND user_id IS NULL)",
            name="human_has_user_ai_has_none",
        ),
        Index(
            "uq_auction_participants_one_seat_per_user",
            "auction_id",
            "user_id",
            unique=True,
            postgresql_where=text("user_id IS NOT NULL"),
        ),
        UniqueConstraint(
            "id", "auction_id", "franchise_id", name="uq_auction_participants_id_auction_franchise"
        ),
        _cfk(
            ["auction_id", "season_year"],
            "auctions",
            ["id", "season_year"],
            "fk_auction_participants_auction_season",
        ),
        _cfk(
            ["franchise_id", "season_year"],
            "franchise_seasons",
            ["franchise_id", "season_year"],
            "fk_auction_participants_franchise_season",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    auction_id: Mapped[uuid.UUID] = _fk("auctions.id")
    season_year: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    seat_number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    franchise_id: Mapped[uuid.UUID] = _fk("franchises.id")
    participant_type: Mapped[str] = mapped_column(String(8), nullable=False)
    user_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    ai_profile_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    joined_at: Mapped[datetime] = _ts(nullable=False)


class AuctionFranchiseBalance(Base):
    __tablename__ = "auction_franchise_balances"
    __table_args__ = (
        UniqueConstraint("auction_id", "franchise_id", name="uq_auction_balances_franchise"),
        CheckConstraint("starting_purse_paise >= 0", name="starting_nonneg"),
        CheckConstraint("spent_paise >= 0", name="spent_nonneg"),
        CheckConstraint("remaining_purse_paise >= 0", name="remaining_nonneg"),
        CheckConstraint(
            "remaining_purse_paise = starting_purse_paise - spent_paise", name="purse_conserved"
        ),
        CheckConstraint("squad_count >= 0 AND overseas_count >= 0", name="counts_nonneg"),
        CheckConstraint("overseas_count <= squad_count", name="overseas_within_squad"),
        _cfk(
            ["auction_id", "season_year"],
            "auctions",
            ["id", "season_year"],
            "fk_auction_balances_auction_season",
        ),
        _cfk(
            ["franchise_season_id", "franchise_id", "season_year"],
            "franchise_seasons",
            ["id", "franchise_id", "season_year"],
            "fk_auction_balances_franchise_season",
        ),
        _cfk(
            ["auction_id", "franchise_id"],
            "auction_participants",
            ["auction_id", "franchise_id"],
            "fk_auction_balances_participant",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    auction_id: Mapped[uuid.UUID] = _fk("auctions.id")
    season_year: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    franchise_id: Mapped[uuid.UUID] = _fk("franchises.id")
    franchise_season_id: Mapped[uuid.UUID] = _fk("franchise_seasons.id")
    total_purse_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    retained_spend_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    starting_purse_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    spent_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    remaining_purse_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    retained_count: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    squad_count: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    overseas_count: Mapped[int] = mapped_column(SmallInteger, nullable=False)


class AuctionSquadEntry(Base):
    __tablename__ = "auction_squad_entries"
    __table_args__ = (
        # One player belongs to at most one franchise per auction: no double sale.
        UniqueConstraint("auction_id", "player_id", name="uq_auction_squad_player"),
        CheckConstraint("source IN ('CARRY_OVER', 'AUCTION')", name="source_valid"),
        CheckConstraint(
            "(source = 'AUCTION') = (lot_id IS NOT NULL)", name="auction_entry_has_lot"
        ),
        CheckConstraint("price_paise IS NULL OR price_paise >= 0", name="price_nonneg"),
        Index("ix_auction_squad_franchise", "auction_id", "franchise_id"),
        _cfk(
            ["auction_id", "franchise_id"],
            "auction_participants",
            ["auction_id", "franchise_id"],
            "fk_auction_squad_participant",
        ),
        _cfk(
            ["lot_id", "auction_id", "player_id"],
            "auction_lots",
            ["id", "auction_id", "player_id"],
            "fk_auction_squad_lot_consistent",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    auction_id: Mapped[uuid.UUID] = _fk("auctions.id")
    franchise_id: Mapped[uuid.UUID] = _fk("franchises.id")
    player_id: Mapped[uuid.UUID] = _fk("players.id")
    source: Mapped[str] = mapped_column(String(12), nullable=False)
    price_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    is_overseas: Mapped[bool] = mapped_column(Boolean, nullable=False)
    lot_id: Mapped[uuid.UUID | None] = _fk("auction_lots.id", nullable=True)
    created_at: Mapped[datetime] = _ts(nullable=False)


class AuctionLot(Base):
    __tablename__ = "auction_lots"
    __table_args__ = (
        UniqueConstraint("auction_id", "lot_number", name="uq_auction_lots_number"),
        UniqueConstraint("auction_id", "player_id", "round", name="uq_auction_lots_player_round"),
        CheckConstraint(_in("status", LOT_STATUSES), name="status_valid"),
        CheckConstraint("reserve_price_paise > 0", name="reserve_positive"),
        CheckConstraint(
            "current_bid_paise IS NULL OR current_bid_paise >= reserve_price_paise",
            name="bid_at_least_reserve",
        ),
        CheckConstraint(
            "(current_bid_paise IS NULL) = (leading_franchise_id IS NULL)", name="leader_has_bid"
        ),
        CheckConstraint(
            "status <> 'SOLD' OR leading_franchise_id IS NOT NULL", name="sold_has_leader"
        ),
        CheckConstraint("bid_count >= 0 AND version >= 0 AND round >= 1", name="counters_valid"),
        Index("ix_auction_lots_queue", "auction_id", "status", "lot_number"),
        Index(
            "ix_auction_lots_deadline", "deadline_at", postgresql_where=text("status = 'BIDDING'")
        ),
        UniqueConstraint("id", "auction_id", "player_id", name="uq_auction_lots_id_auction_player"),
        _cfk(
            ["auction_id", "historical_event_id"],
            "auctions",
            ["id", "historical_event_id"],
            "fk_auction_lots_auction_event",
        ),
        _cfk(
            ["player_auction_record_id", "historical_event_id", "player_id"],
            "player_auction_records",
            ["id", "event_id", "player_id"],
            "fk_auction_lots_record_same_event",
        ),
        _cfk(
            ["leading_participant_id", "auction_id", "leading_franchise_id"],
            "auction_participants",
            ["id", "auction_id", "franchise_id"],
            "fk_auction_lots_leader_seated",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    auction_id: Mapped[uuid.UUID] = _fk("auctions.id")
    historical_event_id: Mapped[uuid.UUID] = _fk("historical_auction_events.id")
    lot_number: Mapped[int] = mapped_column(Integer, nullable=False)
    round: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="1")
    player_id: Mapped[uuid.UUID] = _fk("players.id")
    player_auction_record_id: Mapped[uuid.UUID] = _fk("player_auction_records.id")
    reserve_price_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    is_overseas: Mapped[bool] = mapped_column(Boolean, nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="QUEUED")
    current_bid_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    leading_franchise_id: Mapped[uuid.UUID | None] = _fk("franchises.id", nullable=True)
    leading_participant_id: Mapped[uuid.UUID | None] = _fk("auction_participants.id", nullable=True)
    bid_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    version: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    presented_at: Mapped[datetime | None] = _ts()
    opened_at: Mapped[datetime | None] = _ts()
    deadline_at: Mapped[datetime | None] = _ts()
    closed_at: Mapped[datetime | None] = _ts()
    paused_remaining_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)


class AuctionBid(Base):
    """Accepted bids. Append-only: a trigger rejects UPDATE and DELETE."""

    __tablename__ = "auction_bids"
    __table_args__ = (
        UniqueConstraint("lot_id", "sequence", name="uq_auction_bids_lot_sequence"),
        UniqueConstraint("participant_id", "idempotency_key", name="uq_auction_bids_idempotency"),
        CheckConstraint("amount_paise > 0", name="amount_positive"),
        CheckConstraint("sequence >= 1", name="sequence_positive"),
        CheckConstraint("participant_type IN ('HUMAN', 'AI')", name="participant_type_valid"),
        Index("ix_auction_bids_auction_lot_created", "auction_id", "lot_id", "created_at"),
        UniqueConstraint("id", "lot_id", name="uq_auction_bids_id_lot"),
        _cfk(
            ["lot_id", "auction_id", "player_id"],
            "auction_lots",
            ["id", "auction_id", "player_id"],
            "fk_auction_bids_lot_consistent",
        ),
        _cfk(
            ["participant_id", "auction_id", "franchise_id"],
            "auction_participants",
            ["id", "auction_id", "franchise_id"],
            "fk_auction_bids_participant_consistent",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    auction_id: Mapped[uuid.UUID] = _fk("auctions.id")
    lot_id: Mapped[uuid.UUID] = _fk("auction_lots.id")
    player_id: Mapped[uuid.UUID] = _fk("players.id")
    franchise_id: Mapped[uuid.UUID] = _fk("franchises.id")
    participant_id: Mapped[uuid.UUID] = _fk("auction_participants.id")
    participant_type: Mapped[str] = mapped_column(String(8), nullable=False)
    user_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AuctionBidRejection(Base):
    """Audit log of rejected bid attempts. Never affects financial state."""

    __tablename__ = "auction_bid_rejections"
    __table_args__ = (
        Index("ix_auction_bid_rejections_auction", "auction_id", "created_at"),
        Index(
            "uq_auction_bid_rejections_idempotency",
            "participant_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("participant_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    auction_id: Mapped[uuid.UUID] = _fk("auctions.id")
    lot_id: Mapped[uuid.UUID | None] = _fk("auction_lots.id", nullable=True)
    participant_id: Mapped[uuid.UUID | None] = _fk("auction_participants.id", nullable=True)
    user_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    amount_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    reason_code: Mapped[str] = mapped_column(String(40), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AuctionResult(Base):
    __tablename__ = "auction_results"
    __table_args__ = (
        UniqueConstraint("lot_id", name="uq_auction_results_lot"),
        Index(
            "uq_auction_results_player_sold_once",
            "auction_id",
            "player_id",
            unique=True,
            postgresql_where=text("outcome = 'SOLD'"),
        ),
        CheckConstraint("outcome IN ('SOLD', 'UNSOLD', 'WITHDRAWN')", name="outcome_valid"),
        CheckConstraint(
            "(outcome = 'SOLD') = (franchise_id IS NOT NULL AND price_paise IS NOT NULL)",
            name="sold_has_buyer_and_price",
        ),
        CheckConstraint("price_paise IS NULL OR price_paise > 0", name="price_positive"),
        Index("ix_auction_results_auction", "auction_id", "outcome"),
        _cfk(
            ["lot_id", "auction_id", "player_id"],
            "auction_lots",
            ["id", "auction_id", "player_id"],
            "fk_auction_results_lot_consistent",
        ),
        _cfk(
            ["auction_id", "franchise_id"],
            "auction_participants",
            ["auction_id", "franchise_id"],
            "fk_auction_results_buyer_seated",
        ),
        _cfk(
            ["winning_bid_id", "lot_id"],
            "auction_bids",
            ["id", "lot_id"],
            "fk_auction_results_bid_same_lot",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    auction_id: Mapped[uuid.UUID] = _fk("auctions.id")
    lot_id: Mapped[uuid.UUID] = _fk("auction_lots.id")
    player_id: Mapped[uuid.UUID] = _fk("players.id")
    outcome: Mapped[str] = mapped_column(String(10), nullable=False)
    franchise_id: Mapped[uuid.UUID | None] = _fk("franchises.id", nullable=True)
    price_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    winning_bid_id: Mapped[uuid.UUID | None] = _fk("auction_bids.id", nullable=True)
    decided_by: Mapped[str] = mapped_column(String(12), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AuctionEvent(Base):
    """Ordered event log per auction: the source for WebSocket delivery and replay.

    An AFTER INSERT trigger (migration 0005) sends pg_notify('auction_events', auction_id).
    PostgreSQL delivers it only when the writing transaction commits, so every API process
    learns about every committed event, whichever process or worker wrote it.
    """

    __tablename__ = "auction_events"
    __table_args__ = (
        UniqueConstraint("auction_id", "sequence", name="uq_auction_events_sequence"),
        CheckConstraint("sequence >= 1", name="sequence_positive"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    auction_id: Mapped[uuid.UUID] = _fk("auctions.id")
    sequence: Mapped[int] = mapped_column(BigInteger, nullable=False)
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class WsTicketUse(Base):
    """Each WebSocket ticket id (jti) may open exactly one connection.

    The primary key makes a second use fail atomically, in any process. Rows are purged once
    the ticket has expired, because an expired ticket is rejected by its signature check anyway.
    """

    __tablename__ = "ws_ticket_uses"
    __table_args__ = (Index("ix_ws_ticket_uses_expires_at", "expires_at"),)

    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    auction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("auctions.id", ondelete="CASCADE"), nullable=False
    )
    used_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
