"""Tournament persistence (Phase 9C).

A tournament is created from one completed auction and reuses its season, franchises and
participants by foreign key. Each tournament franchise stores a frozen snapshot of its final
squad, so tournament play can never change or depend on later reads of auction records.

Composite foreign keys keep everything inside one auction and season: a tournament names its
auction together with that auction's season, every tournament franchise must be a seated
participant of that auction, and both sides of every fixture must be franchises of the same
tournament.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

TOURNAMENT_STATUSES = ("DRAFT", "READY", "IN_PROGRESS", "COMPLETED", "CANCELLED")
FIXTURE_STATUSES = ("SCHEDULED", "COMPLETED", "NO_RESULT", "CANCELLED")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _fk(target: str, nullable: bool = False):
    return mapped_column(
        UUID(as_uuid=True), ForeignKey(target, ondelete="RESTRICT"), nullable=nullable
    )


def _ts(nullable: bool = True):
    if nullable:
        return mapped_column(DateTime(timezone=True), nullable=True)
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class Tournament(Base):
    __tablename__ = "tournaments"
    __table_args__ = (
        # One tournament per auction: a repeated create returns the existing one.
        UniqueConstraint("auction_id", name="uq_tournaments_auction"),
        UniqueConstraint("id", "auction_id", name="uq_tournaments_id_auction"),
        CheckConstraint(_in("status", TOURNAMENT_STATUSES), name="status_valid"),
        CheckConstraint("format = 'DOUBLE_ROUND_ROBIN'", name="format_valid"),
        ForeignKeyConstraint(
            ["auction_id", "season_year"],
            ["auctions.id", "auctions.season_year"],
            name="fk_tournaments_auction_season",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    auction_id: Mapped[uuid.UUID] = _fk("auctions.id")
    season_year: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("seasons.year", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="DRAFT")
    format: Mapped[str] = mapped_column(String(24), nullable=False)
    scoring_policy: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_by_user_id: Mapped[uuid.UUID] = _fk("users.id")
    created_at: Mapped[datetime] = _ts(nullable=False)
    ready_at: Mapped[datetime | None] = _ts()
    started_at: Mapped[datetime | None] = _ts()
    ended_at: Mapped[datetime | None] = _ts()


class TournamentFranchise(Base):
    __tablename__ = "tournament_franchises"
    __table_args__ = (
        UniqueConstraint("tournament_id", "franchise_id", name="uq_tournament_franchises_team"),
        CheckConstraint("controller_type IN ('HUMAN', 'AI')", name="controller_valid"),
        CheckConstraint("squad_count >= 0 AND overseas_count >= 0", name="counts_nonneg"),
        ForeignKeyConstraint(
            ["tournament_id", "auction_id"],
            ["tournaments.id", "tournaments.auction_id"],
            name="fk_tournament_franchises_tournament_auction",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["auction_id", "franchise_id"],
            ["auction_participants.auction_id", "auction_participants.franchise_id"],
            name="fk_tournament_franchises_participant",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tournament_id: Mapped[uuid.UUID] = _fk("tournaments.id")
    auction_id: Mapped[uuid.UUID] = _fk("auctions.id")
    franchise_id: Mapped[uuid.UUID] = _fk("franchises.id")
    controller_type: Mapped[str] = mapped_column(String(8), nullable=False)
    controller_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    squad_count: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    overseas_count: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    # Frozen copy of the franchise's final auction squad and purse, taken at creation.
    squad_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)
    snapshot_sha256: Mapped[str] = mapped_column(String(64), nullable=False)


class TournamentFixture(Base):
    __tablename__ = "tournament_fixtures"
    __table_args__ = (
        UniqueConstraint("tournament_id", "fixture_number", name="uq_tournament_fixtures_number"),
        # Each ordered pairing (home, away) is played exactly once in a double round robin.
        UniqueConstraint(
            "tournament_id",
            "home_franchise_id",
            "away_franchise_id",
            name="uq_tournament_fixtures_pairing",
        ),
        CheckConstraint("home_franchise_id <> away_franchise_id", name="no_self_match"),
        CheckConstraint(_in("status", FIXTURE_STATUSES), name="status_valid"),
        CheckConstraint("fixture_number >= 1 AND round >= 1", name="numbers_positive"),
        CheckConstraint(
            "(status = 'COMPLETED') = (winner_franchise_id IS NOT NULL)",
            name="completed_has_winner",
        ),
        CheckConstraint(
            "winner_franchise_id IS NULL OR winner_franchise_id IN "
            "(home_franchise_id, away_franchise_id)",
            name="winner_is_a_side",
        ),
        CheckConstraint(
            "(home_runs IS NULL AND home_balls IS NULL AND away_runs IS NULL "
            "AND away_balls IS NULL) OR (home_runs IS NOT NULL AND home_balls IS NOT NULL "
            "AND away_runs IS NOT NULL AND away_balls IS NOT NULL AND home_runs >= 0 "
            "AND home_balls > 0 AND away_runs >= 0 AND away_balls > 0 "
            "AND home_balls <= 120 AND away_balls <= 120)",
            name="scores_complete_or_absent",
        ),
        CheckConstraint(
            "status IN ('COMPLETED', 'NO_RESULT') OR home_runs IS NULL", name="scores_need_result"
        ),
        Index("ix_tournament_fixtures_status", "tournament_id", "status"),
        ForeignKeyConstraint(
            ["tournament_id", "home_franchise_id"],
            ["tournament_franchises.tournament_id", "tournament_franchises.franchise_id"],
            name="fk_tournament_fixtures_home_entered",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tournament_id", "away_franchise_id"],
            ["tournament_franchises.tournament_id", "tournament_franchises.franchise_id"],
            name="fk_tournament_fixtures_away_entered",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tournament_id: Mapped[uuid.UUID] = _fk("tournaments.id")
    fixture_number: Mapped[int] = mapped_column(Integer, nullable=False)
    round: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    home_franchise_id: Mapped[uuid.UUID] = _fk("franchises.id")
    away_franchise_id: Mapped[uuid.UUID] = _fk("franchises.id")
    status: Mapped[str] = mapped_column(String(10), nullable=False, server_default="SCHEDULED")
    scheduled_at: Mapped[datetime | None] = _ts()
    winner_franchise_id: Mapped[uuid.UUID | None] = _fk("franchises.id", nullable=True)
    home_runs: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    home_balls: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    away_runs: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    away_balls: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    result_summary: Mapped[str | None] = mapped_column(String(200), nullable=True)
    recorded_by_user_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    recorded_at: Mapped[datetime | None] = _ts()
