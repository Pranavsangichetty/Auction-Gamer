"""What leaves PostgreSQL for Snowflake: an explicit allowlist of tables and columns.

Only listed columns are ever selected. Anything not listed stays in PostgreSQL. In particular
users, auth_sessions and ws_ticket_uses are never read, and no user id, email, display name,
password hash or token is exported: human participation is visible only as participant_type.
Free text typed by users (auction and tournament names) is left out as well.

Sync modes:
- REFERENCE: small catalogue tables, fully re-extracted every run and merged by key.
- AUCTION: rows of auctions that reached COMPLETED or CANCELLED. A terminal auction never
  changes again, so its ended_at is a safe incremental watermark.
- TOURNAMENT: rows of tournaments that reached COMPLETED or CANCELLED, by ended_at.
- APPEND: append-only records, by their own timestamp.
"""

from dataclasses import dataclass

REFERENCE, AUCTION, TOURNAMENT, APPEND = "REFERENCE", "AUCTION", "TOURNAMENT", "APPEND"

# Columns that must never be exported, checked by the tests against every dataset.
FORBIDDEN_TABLES = frozenset({"users", "auth_sessions", "ws_ticket_uses"})
FORBIDDEN_COLUMNS = frozenset(
    {
        "user_id",
        "host_user_id",
        "owner_user_id",
        "created_by_user_id",
        "recorded_by_user_id",
        "email",
        "display_name",
        "controller_name",
        "password_hash",
        "join_code",
        "idempotency_key",
        "refresh_token_hash",
        "name",
    }
)


@dataclass(frozen=True)
class Dataset:
    table: str
    mode: str
    columns: tuple[str, ...]
    key: str = "id"
    # APPEND only: the timestamp column used as the watermark.
    cursor: str | None = None
    # APPEND only: rows are eligible once this column is set (for example finished batches).
    ready_when_set: str | None = None


def _d(table: str, mode: str, columns: str, **kw) -> Dataset:
    return Dataset(table, mode, tuple(columns.split()), **kw)


DATASETS: tuple[Dataset, ...] = (
    # Reference data ------------------------------------------------------------------------
    _d(
        "seasons",
        REFERENCE,
        "year competition status auction_format format_verification data_status",
        key="year",
    ),
    _d("franchises", REFERENCE, "id code city is_active verification_status"),
    _d(
        "franchise_seasons",
        REFERENCE,
        "id franchise_id season_year retained_player_count retained_overseas_count "
        "retained_spend_paise remaining_purse_paise total_purse_paise available_slots "
        "available_overseas_slots post_auction_purse_paise post_auction_squad_size "
        "post_auction_overseas_count verification_status",
    ),
    _d(
        "players",
        REFERENCE,
        "id full_name country is_overseas batting_style bowling_style primary_role "
        "secondary_role is_wicketkeeper verification_status",
    ),
    _d("historical_auction_events", REFERENCE, "id code season_year auction_type held_on"),
    _d(
        "player_auction_records",
        REFERENCE,
        "id event_id player_id list_sr_no set_no set_code reserve_price_paise capped_status "
        "previous_team_code outcome buyer_franchise_id final_price_paise outcome_basis "
        "verification_status",
    ),
    _d(
        "franchise_season_rosters",
        REFERENCE,
        "id franchise_id player_id season_year acquisition_type player_auction_record_id "
        "contract_amount_paise is_overseas effective_from effective_to verification_status",
    ),
    _d(
        "auction_rulesets",
        REFERENCE,
        "id code version season_year verification_status historical_eligible",
    ),
    # Finalised auctions --------------------------------------------------------------------
    _d(
        "auctions",
        AUCTION,
        "id season_year ruleset_id rule_mode assumption_preset mode status current_round "
        "created_at locked_at started_at ended_at",
    ),
    _d(
        "auction_participants",
        AUCTION,
        "id auction_id season_year seat_number franchise_id participant_type ai_profile_code "
        "joined_at",
    ),
    _d(
        "auction_franchise_balances",
        AUCTION,
        "id auction_id season_year franchise_id total_purse_paise retained_spend_paise "
        "starting_purse_paise spent_paise remaining_purse_paise retained_count squad_count "
        "overseas_count",
    ),
    _d(
        "auction_lots",
        AUCTION,
        "id auction_id lot_number round player_id reserve_price_paise is_overseas status "
        "current_bid_paise leading_franchise_id bid_count presented_at opened_at closed_at",
    ),
    _d(
        "auction_bids",
        AUCTION,
        "id auction_id lot_id player_id franchise_id participant_id participant_type "
        "amount_paise sequence created_at",
    ),
    _d(
        "auction_results",
        AUCTION,
        "id auction_id lot_id player_id outcome franchise_id price_paise winning_bid_id "
        "decided_by created_at",
    ),
    _d(
        "auction_squad_entries",
        AUCTION,
        "id auction_id franchise_id player_id source price_paise is_overseas lot_id created_at",
    ),
    _d(
        "cfai_decisions",
        AUCTION,
        "id auction_id lot_id participant_id lot_version profile_code action amount_paise "
        "max_justified_bid_paise valuation_paise reason_codes bid_outcome bid_id created_at",
    ),
    # Finalised tournaments -----------------------------------------------------------------
    _d(
        "tournaments",
        TOURNAMENT,
        "id auction_id season_year status format scoring_policy created_at ready_at "
        "started_at ended_at",
    ),
    _d(
        "tournament_franchises",
        TOURNAMENT,
        "id tournament_id auction_id franchise_id controller_type squad_count overseas_count "
        "snapshot_sha256",
    ),
    _d(
        "tournament_fixtures",
        TOURNAMENT,
        "id tournament_id fixture_number round home_franchise_id away_franchise_id status "
        "winner_franchise_id home_runs home_balls away_runs away_balls recorded_at",
    ),
    # Append-only simulation records ----------------------------------------------------------
    _d(
        "simulation_runs",
        APPEND,
        "id season_year seed config summary result_sha256 batch_id batch_index created_at",
        cursor="created_at",
    ),
    _d(
        "simulation_batches",
        APPEND,
        "id season_year config status requested_runs completed_runs failed_runs aggregate "
        "created_at finished_at",
        cursor="finished_at",
        ready_when_set="finished_at",
    ),
    _d(
        "simulation_benchmark_reports",
        APPEND,
        "id batch_ids compatibility_sha256 report report_sha256 created_at",
        cursor="created_at",
    ),
)

BY_TABLE = {d.table: d for d in DATASETS}
