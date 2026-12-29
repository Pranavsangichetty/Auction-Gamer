"""Canonical franchise and player catalogue plus season-specific history.

Identity tables (franchises, players) never hold season facts. Season tables reference a
dataset version and a source so every historical fact keeps its provenance and is never
overwritten by a later season.
"""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.provenance.models import VERIFICATION_CHECK

PRIMARY_ROLES = ("BATTER", "BOWLER", "ALL_ROUNDER", "WICKETKEEPER")
ROLE_CHECK = (
    "primary_role IS NULL OR primary_role IN ('BATTER', 'BOWLER', 'ALL_ROUNDER', 'WICKETKEEPER')"
)


def _fk(target: str, nullable: bool = False) -> Mapped:
    return mapped_column(
        UUID(as_uuid=True), ForeignKey(target, ondelete="RESTRICT"), nullable=nullable
    )


def _ts() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class Franchise(Base):
    __tablename__ = "franchises"
    __table_args__ = (CheckConstraint("code ~ '^[A-Z]{2,5}$'", name="code_format"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(5), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    ipl_profile_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    official_website: Mapped[str | None] = mapped_column(String(500), nullable=True)
    logo_asset_ref: Mapped[str | None] = mapped_column(String(500), nullable=True)
    logo_license_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    source_id: Mapped[uuid.UUID] = _fk("data_sources.id")
    verification_status: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


SEASON_STATUSES = ("DRAFT", "CONFIGURED", "VERIFIED", "ARCHIVED")
SEASON_DATA_STATUSES = (
    "VERIFIED",
    "PARTIALLY_VERIFIED",
    "CONFIGURABLE",
    "NOT_IMPORTED",
    "NOT_YET_AVAILABLE",
)
AUCTION_FORMATS = ("MEGA", "MINI", "UNKNOWN")
FORMAT_VERIFICATION = ("VERIFIED_OFFICIAL", "VERIFIED_SECONDARY", "INFERRED", "UNVERIFIED")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Season(Base):
    """Season registry. A row existing does not make a season playable; see app.seasons."""

    __tablename__ = "seasons"
    __table_args__ = (
        CheckConstraint("year BETWEEN 2008 AND 2100", name="year_range"),
        CheckConstraint(_in("status", SEASON_STATUSES), name="status_valid"),
        CheckConstraint(_in("data_status", SEASON_DATA_STATUSES), name="data_status_valid"),
        CheckConstraint(_in("auction_format", AUCTION_FORMATS), name="auction_format_valid"),
        CheckConstraint(
            _in("format_verification", FORMAT_VERIFICATION), name="format_verification_valid"
        ),
    )

    year: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    competition: Mapped[str] = mapped_column(String(16), nullable=False, server_default="IPL")
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="DRAFT")
    auction_format: Mapped[str] = mapped_column(String(8), nullable=False, server_default="UNKNOWN")
    format_verification: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="UNVERIFIED"
    )
    format_source_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    data_status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="NOT_IMPORTED"
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class FranchiseSeason(Base):
    """One franchise's verified pre- and post-auction position for one season."""

    __tablename__ = "franchise_seasons"
    __table_args__ = (
        UniqueConstraint(
            "franchise_id", "season_year", name="uq_franchise_seasons_franchise_season"
        ),
        # Composite FK target: an auction balance row must name a record of its own season.
        UniqueConstraint(
            "id", "franchise_id", "season_year", name="uq_franchise_seasons_id_franchise_season"
        ),
        CheckConstraint(VERIFICATION_CHECK, name="verification_status_valid"),
        CheckConstraint("retained_player_count >= 0", name="retained_count_nonneg"),
        CheckConstraint(
            "retained_overseas_count >= 0 AND retained_overseas_count <= retained_player_count",
            name="overseas_within_retained",
        ),
        CheckConstraint(
            "retained_spend_paise IS NULL OR retained_spend_paise >= 0", name="spend_nonneg"
        ),
        CheckConstraint(
            "remaining_purse_paise IS NULL OR remaining_purse_paise >= 0", name="remaining_nonneg"
        ),
        CheckConstraint("total_purse_paise IS NULL OR total_purse_paise >= 0", name="total_nonneg"),
        CheckConstraint("available_slots IS NULL OR available_slots >= 0", name="slots_nonneg"),
        CheckConstraint(
            "available_overseas_slots IS NULL OR available_overseas_slots >= 0",
            name="overseas_slots_nonneg",
        ),
        CheckConstraint(
            "post_auction_purse_paise IS NULL OR post_auction_purse_paise >= 0",
            name="post_purse_nonneg",
        ),
        Index("ix_franchise_seasons_season_year", "season_year"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    franchise_id: Mapped[uuid.UUID] = _fk("franchises.id")
    season_year: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("seasons.year", ondelete="RESTRICT"), nullable=False
    )
    retained_player_count: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    retained_overseas_count: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    retained_spend_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    remaining_purse_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    total_purse_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    available_slots: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    available_overseas_slots: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    post_auction_purse_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    post_auction_squad_size: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    post_auction_overseas_count: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    source_id: Mapped[uuid.UUID] = _fk("data_sources.id")
    post_auction_source_id: Mapped[uuid.UUID | None] = _fk("data_sources.id", nullable=True)
    dataset_version_id: Mapped[uuid.UUID] = _fk("dataset_versions.id")
    verification_status: Mapped[str] = mapped_column(String(16), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class Player(Base):
    """Canonical person. Names are not identifiers; see player_source_keys and identity flags."""

    __tablename__ = "players"
    __table_args__ = (
        CheckConstraint(VERIFICATION_CHECK, name="verification_status_valid"),
        CheckConstraint(ROLE_CHECK, name="primary_role_valid"),
        CheckConstraint(
            "secondary_role IS NULL OR secondary_role IN "
            "('BATTER', 'BOWLER', 'ALL_ROUNDER', 'WICKETKEEPER')",
            name="secondary_role_valid",
        ),
        CheckConstraint(
            "batting_style IS NULL OR batting_style IN ('LHB', 'RHB')", name="batting_style_valid"
        ),
        Index("ix_players_normalized_name", "normalized_name"),
        Index("ix_players_is_overseas", "is_overseas"),
        Index("ix_players_primary_role", "primary_role"),
        Index(
            "uq_players_ipl_profile_uuid",
            "ipl_profile_uuid",
            unique=True,
            postgresql_where=text("ipl_profile_uuid IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(150), nullable=False)
    first_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    surname: Mapped[str | None] = mapped_column(String(100), nullable=True)
    country: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_overseas: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    date_of_birth: Mapped[date | None] = mapped_column(Date, nullable=True)
    batting_style: Mapped[str | None] = mapped_column(String(3), nullable=True)
    bowling_style: Mapped[str | None] = mapped_column(String(64), nullable=True)
    primary_role: Mapped[str | None] = mapped_column(String(16), nullable=True)
    secondary_role: Mapped[str | None] = mapped_column(String(16), nullable=True)
    is_wicketkeeper: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    state_association: Mapped[str | None] = mapped_column(String(16), nullable=True)
    ipl_profile_uuid: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    profile_image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    verification_status: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class PlayerSourceKey(Base):
    """Stable source-row identity. Makes imports idempotent without trusting names."""

    __tablename__ = "player_source_keys"
    __table_args__ = (
        UniqueConstraint("source_code", "record_key", name="uq_player_source_keys_source_record"),
        CheckConstraint(
            "match_method IN ('created', 'ipl_profile_uuid', 'name_dob', 'name_exact_unique')",
            name="match_method_valid",
        ),
        Index("ix_player_source_keys_player_id", "player_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    player_id: Mapped[uuid.UUID] = _fk("players.id")
    source_code: Mapped[str] = mapped_column(String(64), nullable=False)
    record_key: Mapped[str] = mapped_column(String(200), nullable=False)
    source_name: Mapped[str] = mapped_column(String(150), nullable=False)
    match_method: Mapped[str] = mapped_column(String(24), nullable=False)


class PlayerIdentityFlag(Base):
    """Two player rows that may be the same person. Reviewed by a human; never auto-merged."""

    __tablename__ = "player_identity_flags"
    __table_args__ = (
        UniqueConstraint("player_id", "candidate_player_id", name="uq_player_identity_flags_pair"),
        CheckConstraint("player_id <> candidate_player_id", name="distinct_players"),
        CheckConstraint(
            "status IN ('open', 'confirmed_same', 'confirmed_distinct')", name="status_valid"
        ),
        CheckConstraint("similarity >= 0 AND similarity <= 1", name="similarity_range"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    player_id: Mapped[uuid.UUID] = _fk("players.id")
    candidate_player_id: Mapped[uuid.UUID] = _fk("players.id")
    reason: Mapped[str] = mapped_column(String(64), nullable=False)
    similarity: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="open")
    created_at: Mapped[datetime] = _ts()


class HistoricalAuctionEvent(Base):
    __tablename__ = "historical_auction_events"
    __table_args__ = (
        UniqueConstraint(
            "season_year", "auction_type", "held_on", name="uq_historical_auction_events_season"
        ),
        UniqueConstraint("id", "season_year", name="uq_historical_auction_events_id_season"),
        CheckConstraint("auction_type IN ('MINI', 'MEGA')", name="auction_type_valid"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    season_year: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("seasons.year", ondelete="RESTRICT"), nullable=False
    )
    auction_type: Mapped[str] = mapped_column(String(8), nullable=False)
    held_on: Mapped[date] = mapped_column(Date, nullable=False)
    venue: Mapped[str | None] = mapped_column(String(200), nullable=True)
    source_id: Mapped[uuid.UUID] = _fk("data_sources.id")
    dataset_version_id: Mapped[uuid.UUID] = _fk("dataset_versions.id")


class PlayerAuctionRecord(Base):
    """Registration (eligibility), participation and outcome of one player in one auction."""

    __tablename__ = "player_auction_records"
    __table_args__ = (
        UniqueConstraint("event_id", "player_id", name="uq_player_auction_records_event_player"),
        UniqueConstraint("event_id", "list_sr_no", name="uq_player_auction_records_event_sr"),
        # Composite FK target: an auction lot must use a record of its own event and player.
        UniqueConstraint(
            "id", "event_id", "player_id", name="uq_player_auction_records_id_event_player"
        ),
        CheckConstraint(VERIFICATION_CHECK, name="verification_status_valid"),
        CheckConstraint("reserve_price_paise > 0", name="reserve_positive"),
        CheckConstraint(
            "outcome IN ('SOLD', 'UNSOLD', 'WITHDRAWN', 'NOT_PRESENTED')", name="outcome_valid"
        ),
        CheckConstraint(
            "capped_status IS NULL OR capped_status IN ('CAPPED', 'UNCAPPED', 'ASSOCIATE')",
            name="capped_status_valid",
        ),
        CheckConstraint(
            "outcome <> 'SOLD' OR "
            "(buyer_franchise_id IS NOT NULL AND final_price_paise IS NOT NULL)",
            name="sold_has_buyer_and_price",
        ),
        CheckConstraint(
            "outcome = 'SOLD' OR (buyer_franchise_id IS NULL AND final_price_paise IS NULL)",
            name="unsold_has_no_buyer",
        ),
        CheckConstraint(
            "final_price_paise IS NULL OR final_price_paise >= reserve_price_paise",
            name="final_at_least_reserve",
        ),
        Index("ix_player_auction_records_event_outcome", "event_id", "outcome"),
        Index("ix_player_auction_records_buyer", "buyer_franchise_id", "event_id"),
        Index("ix_player_auction_records_player_id", "player_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    event_id: Mapped[uuid.UUID] = _fk("historical_auction_events.id")
    player_id: Mapped[uuid.UUID] = _fk("players.id")
    list_sr_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    set_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    set_code: Mapped[str | None] = mapped_column(String(8), nullable=True)
    reserve_price_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    capped_status: Mapped[str | None] = mapped_column(String(10), nullable=True)
    previous_team_code: Mapped[str | None] = mapped_column(String(5), nullable=True)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    buyer_franchise_id: Mapped[uuid.UUID | None] = _fk("franchises.id", nullable=True)
    final_price_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    registration_source_id: Mapped[uuid.UUID] = _fk("data_sources.id")
    outcome_source_id: Mapped[uuid.UUID] = _fk("data_sources.id")
    outcome_basis: Mapped[str] = mapped_column(String(32), nullable=False)
    dataset_version_id: Mapped[uuid.UUID] = _fk("dataset_versions.id")
    verification_status: Mapped[str] = mapped_column(String(16), nullable=False)


class FranchiseSeasonRoster(Base):
    __tablename__ = "franchise_season_rosters"
    __table_args__ = (
        UniqueConstraint(
            "franchise_id", "player_id", "season_year", "acquisition_type", name="uq_rosters_entry"
        ),
        CheckConstraint(VERIFICATION_CHECK, name="verification_status_valid"),
        CheckConstraint(
            "acquisition_type IN ('RETAINED', 'TRADE', 'AUCTION', 'REPLACEMENT')",
            name="acquisition_type_valid",
        ),
        CheckConstraint(
            "acquisition_type <> 'AUCTION' OR player_auction_record_id IS NOT NULL",
            name="auction_entry_has_record",
        ),
        CheckConstraint(
            "contract_amount_paise IS NULL OR contract_amount_paise >= 0", name="amount_nonneg"
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from", name="effective_range"
        ),
        # A player can hold only one open roster spot per season.
        Index(
            "uq_rosters_one_open_spot_per_season",
            "player_id",
            "season_year",
            unique=True,
            postgresql_where=text("effective_to IS NULL"),
        ),
        Index("ix_rosters_franchise_season", "franchise_id", "season_year"),
        Index("ix_rosters_season_acquisition", "season_year", "acquisition_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    franchise_id: Mapped[uuid.UUID] = _fk("franchises.id")
    player_id: Mapped[uuid.UUID] = _fk("players.id")
    season_year: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("seasons.year", ondelete="RESTRICT"), nullable=False
    )
    acquisition_type: Mapped[str] = mapped_column(String(16), nullable=False)
    player_auction_record_id: Mapped[uuid.UUID | None] = _fk(
        "player_auction_records.id", nullable=True
    )
    contract_amount_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    is_overseas: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    source_id: Mapped[uuid.UUID] = _fk("data_sources.id")
    dataset_version_id: Mapped[uuid.UUID] = _fk("dataset_versions.id")
    verification_status: Mapped[str] = mapped_column(String(16), nullable=False)


class PlayerRelease(Base):
    __tablename__ = "player_releases"
    __table_args__ = (
        UniqueConstraint(
            "franchise_id", "player_id", "season_year", name="uq_player_releases_entry"
        ),
        CheckConstraint(VERIFICATION_CHECK, name="verification_status_valid"),
        CheckConstraint(
            "previous_contract_paise IS NULL OR previous_contract_paise >= 0", name="amount_nonneg"
        ),
        Index("ix_player_releases_season", "season_year", "franchise_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    franchise_id: Mapped[uuid.UUID] = _fk("franchises.id")
    player_id: Mapped[uuid.UUID] = _fk("players.id")
    season_year: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("seasons.year", ondelete="RESTRICT"), nullable=False
    )
    previous_contract_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    is_overseas: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    released_on: Mapped[date] = mapped_column(Date, nullable=False)
    source_id: Mapped[uuid.UUID] = _fk("data_sources.id")
    dataset_version_id: Mapped[uuid.UUID] = _fk("dataset_versions.id")
    verification_status: Mapped[str] = mapped_column(String(16), nullable=False)


class PlayerSeasonStat(Base):
    """Season performance metrics. Structure only in Phase 2: no permitted source imported yet."""

    __tablename__ = "player_season_stats"
    __table_args__ = (
        UniqueConstraint(
            "player_id",
            "season_year",
            "competition",
            "metric_schema_version",
            name="uq_player_season_stats_key",
        ),
        CheckConstraint(VERIFICATION_CHECK, name="verification_status_valid"),
        CheckConstraint("appearances IS NULL OR appearances >= 0", name="appearances_nonneg"),
        Index("ix_player_season_stats_player", "player_id", "season_year", "competition"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    player_id: Mapped[uuid.UUID] = _fk("players.id")
    season_year: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    competition: Mapped[str] = mapped_column(String(16), nullable=False)
    metric_schema_version: Mapped[str] = mapped_column(String(16), nullable=False)
    appearances: Mapped[int | None] = mapped_column(Integer, nullable=True)
    runs: Mapped[int | None] = mapped_column(Integer, nullable=True)
    balls_faced: Mapped[int | None] = mapped_column(Integer, nullable=True)
    wickets: Mapped[int | None] = mapped_column(Integer, nullable=True)
    balls_bowled: Mapped[int | None] = mapped_column(Integer, nullable=True)
    runs_conceded: Mapped[int | None] = mapped_column(Integer, nullable=True)
    catches: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stumpings: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_id: Mapped[uuid.UUID] = _fk("data_sources.id")
    dataset_version_id: Mapped[uuid.UUID] = _fk("dataset_versions.id")
    verification_status: Mapped[str] = mapped_column(String(16), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
