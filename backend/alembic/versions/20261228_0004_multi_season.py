"""multi-season registry and season isolation

Adds the season registry columns, seeds the registry for 2022 to 2027 (formats only where an
official page states them; no players, purses or outcomes), adds rule verification columns and
enforces season isolation with composite foreign keys. Existing Phase 3 rows are backfilled from
their auction, so no data changes meaning. Fully reversible.

Revision ID: 0004_multi_season
Revises: 0003_auction_engine
Create Date: 2026-12-28 23:40:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004_multi_season"
down_revision: str | None = "0003_auction_engine"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OVERVIEW = "https://www.iplt20.com/auction/{year}"
RETENTION_2026 = "https://www.iplt20.com/news/article/tata-ipl-2026-player-retentions-announced"

# (year, name, status, format, format_verification, format_source, data_status, notes)
SEASONS = (
    (
        2022,
        "TATA IPL 2022",
        "DRAFT",
        "MEGA",
        "VERIFIED_OFFICIAL",
        OVERVIEW.format(year=2022),
        "NOT_IMPORTED",
        "Official auction overview names it the IPL 2022 Mega Auction. No season data imported.",
    ),
    (
        2023,
        "TATA IPL 2023",
        "DRAFT",
        "MINI",
        "INFERRED",
        OVERVIEW.format(year=2023),
        "NOT_IMPORTED",
        "Official overview says Player Auction; mini is inferred from the cycle and not stated. "
        "No season data imported.",
    ),
    (
        2024,
        "TATA IPL 2024",
        "DRAFT",
        "MINI",
        "INFERRED",
        OVERVIEW.format(year=2024),
        "NOT_IMPORTED",
        "Official overview says Player Auction; mini is inferred from the cycle and not stated. "
        "No season data imported.",
    ),
    (
        2025,
        "TATA IPL 2025",
        "DRAFT",
        "MEGA",
        "VERIFIED_OFFICIAL",
        OVERVIEW.format(year=2025),
        "NOT_IMPORTED",
        "Official auction overview names it the IPL 2025 Mega Auction. No season data imported.",
    ),
    (
        2026,
        "TATA IPL 2026",
        "CONFIGURED",
        "MINI",
        "VERIFIED_OFFICIAL",
        RETENTION_2026,
        "PARTIALLY_VERIFIED",
        "Imported in Phase 2 from official sources. Open source conflicts remain; see "
        "/api/v1/admin/data-quality.",
    ),
    (
        2027,
        "TATA IPL 2027",
        "DRAFT",
        "UNKNOWN",
        "UNVERIFIED",
        None,
        "CONFIGURABLE",
        "Future or configurable season. Official 2027 auction pages appear to exist but nothing "
        "has been reviewed or imported, so no rules, players or outcomes are recorded.",
    ),
)
SEEDED_YEARS = (2022, 2023, 2024, 2025, 2027)


def _ck(table: str, name: str, sql: str) -> None:
    op.create_check_constraint(op.f(f"ck_{table}_{name}"), table, sql)


def upgrade() -> None:
    # Season registry --------------------------------------------------------------------
    for column in (
        sa.Column("status", sa.String(12), server_default="DRAFT", nullable=False),
        sa.Column("auction_format", sa.String(8), server_default="UNKNOWN", nullable=False),
        sa.Column(
            "format_verification", sa.String(20), server_default="UNVERIFIED", nullable=False
        ),
        sa.Column("format_source_url", sa.String(500), nullable=True),
        sa.Column("data_status", sa.String(20), server_default="NOT_IMPORTED", nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    ):
        op.add_column("seasons", column)
    _ck(
        "seasons",
        "status_valid",
        "status IN ('DRAFT', 'CONFIGURED', 'VERIFIED', 'ARCHIVED')",
    )
    _ck(
        "seasons",
        "data_status_valid",
        "data_status IN ('VERIFIED', 'PARTIALLY_VERIFIED', 'CONFIGURABLE', 'NOT_IMPORTED', "
        "'NOT_YET_AVAILABLE')",
    )
    _ck("seasons", "auction_format_valid", "auction_format IN ('MEGA', 'MINI', 'UNKNOWN')")
    _ck(
        "seasons",
        "format_verification_valid",
        "format_verification IN ('VERIFIED_OFFICIAL', 'VERIFIED_SECONDARY', 'INFERRED', "
        "'UNVERIFIED')",
    )
    seed = sa.text(
        "INSERT INTO seasons (year, competition, name, status, auction_format, "
        "format_verification, format_source_url, data_status, notes) "
        "VALUES (:year, 'IPL', :name, :status, :fmt, :fv, :src, :ds, :notes) "
        "ON CONFLICT (year) DO UPDATE SET status = EXCLUDED.status, "
        "auction_format = EXCLUDED.auction_format, "
        "format_verification = EXCLUDED.format_verification, "
        "format_source_url = EXCLUDED.format_source_url, data_status = EXCLUDED.data_status, "
        "notes = EXCLUDED.notes, updated_at = now()"
    )
    for year, name, status, fmt, fv, src, ds, notes in SEASONS:
        op.get_bind().execute(
            seed,
            {
                "year": year,
                "name": name,
                "status": status,
                "fmt": fmt,
                "fv": fv,
                "src": src,
                "ds": ds,
                "notes": notes,
            },
        )

    # Ruleset verification ------------------------------------------------------------------
    op.add_column(
        "auction_rulesets",
        sa.Column(
            "verification_status", sa.String(20), server_default="UNVERIFIED", nullable=False
        ),
    )
    op.add_column(
        "auction_rulesets",
        sa.Column(
            "historical_eligible", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    _ck(
        "auction_rulesets",
        "verification_status_valid",
        "verification_status IN ('VERIFIED', 'PARTIALLY_VERIFIED', 'UNVERIFIED')",
    )
    # The only existing ruleset (IPL 2026 v1) has verified and unconfirmed essential rules.
    op.execute(
        "UPDATE auction_rulesets SET verification_status = 'PARTIALLY_VERIFIED' "
        "WHERE code = 'IPL_2026_MINI_HISTORICAL' AND version = 1"
    )

    # Referenced-side unique keys for composite foreign keys --------------------------------
    op.create_unique_constraint(
        "uq_franchise_seasons_id_franchise_season",
        "franchise_seasons",
        ["id", "franchise_id", "season_year"],
    )
    op.create_unique_constraint(
        "uq_historical_auction_events_id_season", "historical_auction_events", ["id", "season_year"]
    )
    op.create_unique_constraint(
        "uq_player_auction_records_id_event_player",
        "player_auction_records",
        ["id", "event_id", "player_id"],
    )
    op.create_unique_constraint(
        "uq_auction_rulesets_id_season", "auction_rulesets", ["id", "season_year"]
    )
    op.create_unique_constraint("uq_auctions_id_season", "auctions", ["id", "season_year"])
    op.create_unique_constraint("uq_auctions_id_event", "auctions", ["id", "historical_event_id"])
    op.create_index("ix_auctions_season", "auctions", ["season_year"])
    op.create_unique_constraint(
        "uq_auction_participants_id_auction_franchise",
        "auction_participants",
        ["id", "auction_id", "franchise_id"],
    )
    op.create_unique_constraint(
        "uq_auction_lots_id_auction_player", "auction_lots", ["id", "auction_id", "player_id"]
    )
    op.create_unique_constraint("uq_auction_bids_id_lot", "auction_bids", ["id", "lot_id"])

    # New season columns, backfilled from the owning auction --------------------------------
    op.add_column("auction_participants", sa.Column("season_year", sa.SmallInteger()))
    op.execute(
        "UPDATE auction_participants p SET season_year = a.season_year "
        "FROM auctions a WHERE a.id = p.auction_id"
    )
    op.alter_column("auction_participants", "season_year", nullable=False)
    op.add_column("auction_franchise_balances", sa.Column("season_year", sa.SmallInteger()))
    op.execute(
        "UPDATE auction_franchise_balances b SET season_year = a.season_year "
        "FROM auctions a WHERE a.id = b.auction_id"
    )
    op.alter_column("auction_franchise_balances", "season_year", nullable=False)
    op.add_column("auction_lots", sa.Column("historical_event_id", sa.UUID()))
    op.execute(
        "UPDATE auction_lots l SET historical_event_id = a.historical_event_id "
        "FROM auctions a WHERE a.id = l.auction_id"
    )
    op.alter_column("auction_lots", "historical_event_id", nullable=False)
    op.create_foreign_key(
        op.f("fk_auction_lots_historical_event_id_historical_auction_events"),
        "auction_lots",
        "historical_auction_events",
        ["historical_event_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    # Composite foreign keys. Existing rows are validated as each one is created. -----------
    for name, table, cols, target, refcols in COMPOSITE_FKS:
        op.create_foreign_key(name, table, target, cols, refcols, ondelete="RESTRICT")


COMPOSITE_FKS = (
    (
        "fk_auctions_ruleset_same_season",
        "auctions",
        ["ruleset_id", "season_year"],
        "auction_rulesets",
        ["id", "season_year"],
    ),
    (
        "fk_auctions_event_same_season",
        "auctions",
        ["historical_event_id", "season_year"],
        "historical_auction_events",
        ["id", "season_year"],
    ),
    (
        "fk_auction_participants_auction_season",
        "auction_participants",
        ["auction_id", "season_year"],
        "auctions",
        ["id", "season_year"],
    ),
    (
        "fk_auction_participants_franchise_season",
        "auction_participants",
        ["franchise_id", "season_year"],
        "franchise_seasons",
        ["franchise_id", "season_year"],
    ),
    (
        "fk_auction_balances_auction_season",
        "auction_franchise_balances",
        ["auction_id", "season_year"],
        "auctions",
        ["id", "season_year"],
    ),
    (
        "fk_auction_balances_franchise_season",
        "auction_franchise_balances",
        ["franchise_season_id", "franchise_id", "season_year"],
        "franchise_seasons",
        ["id", "franchise_id", "season_year"],
    ),
    (
        "fk_auction_balances_participant",
        "auction_franchise_balances",
        ["auction_id", "franchise_id"],
        "auction_participants",
        ["auction_id", "franchise_id"],
    ),
    (
        "fk_auction_squad_participant",
        "auction_squad_entries",
        ["auction_id", "franchise_id"],
        "auction_participants",
        ["auction_id", "franchise_id"],
    ),
    (
        "fk_auction_squad_lot_consistent",
        "auction_squad_entries",
        ["lot_id", "auction_id", "player_id"],
        "auction_lots",
        ["id", "auction_id", "player_id"],
    ),
    (
        "fk_auction_lots_auction_event",
        "auction_lots",
        ["auction_id", "historical_event_id"],
        "auctions",
        ["id", "historical_event_id"],
    ),
    (
        "fk_auction_lots_record_same_event",
        "auction_lots",
        ["player_auction_record_id", "historical_event_id", "player_id"],
        "player_auction_records",
        ["id", "event_id", "player_id"],
    ),
    (
        "fk_auction_lots_leader_seated",
        "auction_lots",
        ["leading_participant_id", "auction_id", "leading_franchise_id"],
        "auction_participants",
        ["id", "auction_id", "franchise_id"],
    ),
    (
        "fk_auction_bids_lot_consistent",
        "auction_bids",
        ["lot_id", "auction_id", "player_id"],
        "auction_lots",
        ["id", "auction_id", "player_id"],
    ),
    (
        "fk_auction_bids_participant_consistent",
        "auction_bids",
        ["participant_id", "auction_id", "franchise_id"],
        "auction_participants",
        ["id", "auction_id", "franchise_id"],
    ),
    (
        "fk_auction_results_lot_consistent",
        "auction_results",
        ["lot_id", "auction_id", "player_id"],
        "auction_lots",
        ["id", "auction_id", "player_id"],
    ),
    (
        "fk_auction_results_buyer_seated",
        "auction_results",
        ["auction_id", "franchise_id"],
        "auction_participants",
        ["auction_id", "franchise_id"],
    ),
    (
        "fk_auction_results_bid_same_lot",
        "auction_results",
        ["winning_bid_id", "lot_id"],
        "auction_bids",
        ["id", "lot_id"],
    ),
)


def downgrade() -> None:
    for name, table, *_ in reversed(COMPOSITE_FKS):
        op.drop_constraint(name, table, type_="foreignkey")
    op.drop_constraint(
        op.f("fk_auction_lots_historical_event_id_historical_auction_events"),
        "auction_lots",
        type_="foreignkey",
    )
    op.drop_column("auction_lots", "historical_event_id")
    op.drop_column("auction_franchise_balances", "season_year")
    op.drop_column("auction_participants", "season_year")
    for name, table in (
        ("uq_auction_bids_id_lot", "auction_bids"),
        ("uq_auction_lots_id_auction_player", "auction_lots"),
        ("uq_auction_participants_id_auction_franchise", "auction_participants"),
        ("uq_auctions_id_event", "auctions"),
        ("uq_auctions_id_season", "auctions"),
        ("uq_auction_rulesets_id_season", "auction_rulesets"),
        ("uq_player_auction_records_id_event_player", "player_auction_records"),
        ("uq_historical_auction_events_id_season", "historical_auction_events"),
        ("uq_franchise_seasons_id_franchise_season", "franchise_seasons"),
    ):
        op.drop_constraint(name, table, type_="unique")
    op.drop_index("ix_auctions_season", table_name="auctions")
    op.drop_constraint(
        op.f("ck_auction_rulesets_verification_status_valid"), "auction_rulesets", type_="check"
    )
    op.drop_column("auction_rulesets", "historical_eligible")
    op.drop_column("auction_rulesets", "verification_status")
    # Remove only the registry rows this migration added and nothing references. A season that
    # has since gained data keeps its row; the RESTRICT foreign keys make that explicit.
    op.get_bind().execute(
        sa.text(
            "DELETE FROM seasons s WHERE s.year = ANY(:years) "
            "AND NOT EXISTS (SELECT 1 FROM franchise_seasons x WHERE x.season_year = s.year) "
            "AND NOT EXISTS "
            "(SELECT 1 FROM historical_auction_events x WHERE x.season_year = s.year) "
            "AND NOT EXISTS (SELECT 1 FROM auction_rulesets x WHERE x.season_year = s.year) "
            "AND NOT EXISTS (SELECT 1 FROM auctions x WHERE x.season_year = s.year)"
        ),
        {"years": list(SEEDED_YEARS)},
    )
    for name in ("format_verification_valid", "auction_format_valid", "data_status_valid"):
        op.drop_constraint(op.f(f"ck_seasons_{name}"), "seasons", type_="check")
    op.drop_constraint(op.f("ck_seasons_status_valid"), "seasons", type_="check")
    for column in (
        "updated_at",
        "created_at",
        "notes",
        "data_status",
        "format_source_url",
        "format_verification",
        "auction_format",
        "status",
    ):
        op.drop_column("seasons", column)
