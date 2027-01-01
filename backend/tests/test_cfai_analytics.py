"""Phase 11C: CFAI analytics views.

Offline tests check the SQL itself: sources, fields, privacy and idempotent DDL. The live
tests run the real view SQL in Snowflake over TEMPORARY fixture tables (session scoped, never
touching the synced RAW data) and are opt-in with AG_SNOWFLAKE_LIVE_TESTS=1.
"""

import json
import os
import uuid

import pytest

from app.analytics import cfai
from app.analytics.datasets import BY_TABLE, FORBIDDEN_COLUMNS, FORBIDDEN_TABLES

VIEW_NAMES = {v.name for v in cfai.VIEWS}


def test_views_read_only_allowlisted_raw_tables_and_earlier_views():
    seen: set[str] = set()
    for view in cfai.VIEWS:
        for src in cfai.sources(view):
            if src in VIEW_NAMES:
                assert src in seen, f"{view.name} reads {src} before it is built"
            else:
                assert src in BY_TABLE, f"{view.name} reads unlisted table {src}"
                assert src not in FORBIDDEN_TABLES
        seen.add(view.name)


def test_every_field_is_an_allowlisted_column_of_a_source_table():
    for view in cfai.VIEWS:
        raw = [BY_TABLE[s] for s in cfai.sources(view) if s in BY_TABLE]
        allowed = {c for ds in raw for c in ds.columns}
        for f in cfai.fields(view):
            assert f in allowed, f"{view.name} reads RECORD:{f} which is not exported"
            assert f not in FORBIDDEN_COLUMNS


def test_no_personal_or_free_text_output_columns():
    banned = ("EMAIL", "USER", "DISPLAY_NAME", "CONTROLLER_NAME", "JOIN_CODE", "TOKEN")
    for view in cfai.VIEWS:
        body = view.body.upper()
        for word in banned:
            assert f"AS {word}" not in body and f"{word}_ID" not in body, (view.name, word)


def test_predictions_are_labelled_apart_from_observations():
    body = cfai.BY_NAME["CFAI_DECISION_OUTCOMES"].body
    assert "valuation_paise::number AS PREDICTED_VALUATION_PAISE" in body
    assert "max_justified_bid_paise::number AS PREDICTED_MAX_JUSTIFIED_BID_PAISE" in body
    assert "AS OBSERVED_FINAL_PRICE_PAISE" in body and "AS OBSERVED_WON_LOT" in body


def test_render_resolves_every_source_and_ddl_is_idempotent():
    resolve = cfai.schema_resolver("auction_gamer_analytics", "raw")
    for view in cfai.VIEWS:
        sql = cfai.create_view_sql(view, resolve)
        assert "{" not in sql and "}" not in sql
        assert sql.startswith(f"CREATE OR REPLACE VIEW AUCTION_GAMER_ANALYTICS.RAW.{view.name} ")
        assert sql == cfai.create_view_sql(view, resolve)  # deterministic


def test_resolver_rejects_unsafe_identifiers():
    with pytest.raises(ValueError):
        cfai.schema_resolver("db", "raw; drop table x")("players")


def test_build_executes_each_view_once_in_order():
    class Cur:
        def __init__(self, log):
            self.log = log

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql):
            self.log.append(sql)

    class Conn:
        log: list[str] = []

        def cursor(self):
            return Cur(self.log)

    conn = Conn()
    names = cfai.build(conn, "DB", "RAW")
    assert [n.rsplit(".", 1)[1] for n in names] == [v.name for v in cfai.VIEWS]
    assert len(conn.log) == len(cfai.VIEWS)


def test_no_snowflake_import_at_app_startup():
    import sys

    import app.main  # noqa: F401

    assert "snowflake.connector" not in sys.modules or os.environ.get("AG_SNOWFLAKE_LIVE_TESTS")


# Live tests ----------------------------------------------------------------------------------

live = pytest.mark.skipif(
    os.environ.get("AG_SNOWFLAKE_LIVE_TESTS") != "1", reason="set AG_SNOWFLAKE_LIVE_TESTS=1"
)
RAW_SOURCES = sorted({s for v in cfai.VIEWS for s in cfai.sources(v) if s in BY_TABLE})


def _id() -> str:
    return str(uuid.uuid4())


A, L1, L2, L3 = _id(), _id(), _id(), _id()
FR1, FR2, PA1, PA2, PL1, PL2, PL3 = (_id() for _ in range(7))

FIXTURE = {
    "auctions": [
        {
            "id": A,
            "season_year": 2026,
            "mode": "SOLO",
            "rule_mode": "OFFICIAL",
            "status": "COMPLETED",
            "started_at": "2026-01-01T10:00:00+00:00",
            "ended_at": "2026-01-01T10:30:00+00:00",
        },
    ],
    "franchises": [{"id": FR1, "code": "AAA"}, {"id": FR2, "code": "BBB"}],
    "players": [
        {"id": PL1, "full_name": "Player One", "primary_role": "BATTER", "is_wicketkeeper": False},
        {"id": PL2, "full_name": "Player Two", "primary_role": "BOWLER", "is_wicketkeeper": False},
        # Incomplete source record: no role.
        {"id": PL3, "full_name": "Player Three", "primary_role": None},
    ],
    "auction_participants": [
        {"id": PA1, "auction_id": A, "franchise_id": FR1, "participant_type": "HUMAN"},
        {
            "id": PA2,
            "auction_id": A,
            "franchise_id": FR2,
            "participant_type": "AI",
            "ai_profile_code": "BALANCED_FRANCHISE",
        },
    ],
    "auction_franchise_balances": [
        {
            "id": _id(),
            "auction_id": A,
            "franchise_id": FR1,
            "total_purse_paise": 1000,
            "retained_spend_paise": 200,
            "starting_purse_paise": 800,
            "spent_paise": 300,
            "remaining_purse_paise": 500,
            "retained_count": 1,
            "squad_count": 2,
            "overseas_count": 1,
        },
        {
            "id": _id(),
            "auction_id": A,
            "franchise_id": FR2,
            "total_purse_paise": 1000,
            "retained_spend_paise": 0,
            "starting_purse_paise": 1000,
            "spent_paise": 0,
            "remaining_purse_paise": 1000,
            "retained_count": 0,
            "squad_count": 0,
            "overseas_count": 0,
        },
    ],
    "auction_lots": [
        {
            "id": L1,
            "auction_id": A,
            "lot_number": 1,
            "round": 1,
            "player_id": PL1,
            "reserve_price_paise": 100,
            "is_overseas": True,
            "status": "SOLD",
        },
        {
            "id": L2,
            "auction_id": A,
            "lot_number": 2,
            "round": 1,
            "player_id": PL2,
            "reserve_price_paise": 50,
            "is_overseas": False,
            "status": "UNSOLD",
        },
        # Lot with no result yet.
        {
            "id": L3,
            "auction_id": A,
            "lot_number": 3,
            "round": 1,
            "player_id": PL3,
            "reserve_price_paise": None,
            "is_overseas": False,
            "status": "PENDING",
        },
    ],
    "auction_bids": [
        {
            "id": _id(),
            "auction_id": A,
            "lot_id": L1,
            "franchise_id": FR2,
            "participant_type": "AI",
            "amount_paise": 100,
        },
        {
            "id": _id(),
            "auction_id": A,
            "lot_id": L1,
            "franchise_id": FR1,
            "participant_type": "HUMAN",
            "amount_paise": 300,
        },
    ],
    "auction_results": [
        {
            "id": _id(),
            "auction_id": A,
            "lot_id": L1,
            "outcome": "SOLD",
            "franchise_id": FR1,
            "price_paise": 300,
            "decided_by": "CLOCK",
            "created_at": "2026-01-01T10:05:00+00:00",
        },
        {
            "id": _id(),
            "auction_id": A,
            "lot_id": L2,
            "outcome": "UNSOLD",
            "franchise_id": None,
            "price_paise": None,
            "decided_by": "CLOCK",
            "created_at": "2026-01-01T10:06:00+00:00",
        },
    ],
    "auction_squad_entries": [
        {
            "id": _id(),
            "auction_id": A,
            "franchise_id": FR1,
            "player_id": PL1,
            "source": "AUCTION",
            "price_paise": 300,
            "is_overseas": True,
        },
        {
            "id": _id(),
            "auction_id": A,
            "franchise_id": FR1,
            "player_id": PL3,
            "source": "CARRY_OVER",
            "price_paise": 200,
            "is_overseas": False,
        },
    ],
    "cfai_decisions": [
        {
            "id": _id(),
            "auction_id": A,
            "lot_id": L1,
            "participant_id": PA2,
            "lot_version": 0,
            "profile_code": "BALANCED_FRANCHISE",
            "action": "BID",
            "amount_paise": 100,
            "valuation_paise": 250,
            "max_justified_bid_paise": 280,
            "reason_codes": ["VALUE"],
            "bid_outcome": "ACCEPTED",
            "created_at": "2026-01-01T10:01:00+00:00",
        },
        {
            "id": _id(),
            "auction_id": A,
            "lot_id": L2,
            "participant_id": PA2,
            "lot_version": 0,
            "profile_code": "BALANCED_FRANCHISE",
            "action": "PASS",
            "valuation_paise": 40,
            "max_justified_bid_paise": 45,
            "reason_codes": [],
            "bid_outcome": None,
            "created_at": "2026-01-01T10:02:00+00:00",
        },
        # Decision on a lot with no result: predictions only, no observation.
        {
            "id": _id(),
            "auction_id": A,
            "lot_id": L3,
            "participant_id": PA2,
            "lot_version": 0,
            "profile_code": "BALANCED_FRANCHISE",
            "action": "BID",
            "amount_paise": 10,
            "valuation_paise": None,
            "max_justified_bid_paise": None,
            "reason_codes": [],
            "bid_outcome": "LOT_CLOSED",
            "created_at": "2026-01-01T10:03:00+00:00",
        },
    ],
}


@pytest.fixture(scope="module")
def sf():
    from app.analytics.config import SnowflakeSettings
    from app.analytics.sink import connect

    s = SnowflakeSettings()
    conn = connect(s)
    prefix = f"TMP_CFAI_{uuid.uuid4().hex[:8]}_"
    yield conn, s, prefix
    conn.close()  # temporary tables and views end with the session


def _load(sf, data: dict):
    conn, s, prefix = sf
    with conn.cursor() as cur:
        for table in RAW_SOURCES:
            name = f"{s.database}.{s.raw_schema}.{prefix}{table}".upper()
            cur.execute(
                f"CREATE OR REPLACE TEMPORARY TABLE {name} "
                "(RECORD_KEY STRING, RECORD VARIANT, RECORD_SHA256 STRING, SOURCE_TABLE STRING)"
            )
            for row in data.get(table, []):
                cur.execute(
                    f"INSERT INTO {name} SELECT %s, PARSE_JSON(%s), 'x', %s",
                    (str(row.get("id")), json.dumps(row), table.upper()),
                )
    return cfai.build(conn, s.database, s.raw_schema, prefix, temporary=True)


def _rows(sf, view: str) -> list[dict]:
    conn, s, prefix = sf
    with conn.cursor() as cur:
        cur.execute(f"SELECT * FROM {s.database}.{s.raw_schema}.{prefix}{view}".upper())
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


@live
def test_live_empty_sources_yield_empty_views(sf):
    _load(sf, {})
    for view in cfai.VIEWS:
        assert _rows(sf, view.name) == [], view.name


@live
def test_live_known_records_nulls_and_repeat_builds(sf):
    _load(sf, FIXTURE)
    first = {v.name: _rows(sf, v.name) for v in cfai.VIEWS}
    conn, s, prefix = sf
    cfai.build(conn, s.database, s.raw_schema, prefix, temporary=True)  # rebuild: same answers
    again = {v.name: _rows(sf, v.name) for v in cfai.VIEWS}
    assert first == again

    purse = {r["FRANCHISE_CODE"]: r for r in first["CFAI_FRANCHISE_PURSE"]}
    assert purse["AAA"]["REMAINING_PURSE_PAISE"] == 500
    assert purse["AAA"]["AUCTION_SPEND_PAISE"] == 300 and purse["AAA"]["SPEND_RECONCILES"]
    assert float(purse["AAA"]["PURSE_USED_RATIO"]) == 0.375
    assert purse["AAA"]["CONTROLLER_TYPE"] == "HUMAN"
    assert purse["BBB"]["AUCTION_BUYS"] == 0 and purse["BBB"]["SPEND_RECONCILES"]

    roles = {r["PRIMARY_ROLE"]: r for r in first["CFAI_SQUAD_COMPOSITION"]}
    assert roles["BATTER"]["AUCTION_BUYS"] == 1 and roles["BATTER"]["OVERSEAS_COUNT"] == 1
    assert roles["UNKNOWN"]["CARRY_OVERS"] == 1 and roles["UNKNOWN"]["AUCTION_SPEND_PAISE"] == 0

    lots = {r["LOT_NUMBER"]: r for r in first["CFAI_LOT_COMPETITION"]}
    assert lots[1]["FINAL_PRICE_PAISE"] == 300 and lots[1]["BUYER_FRANCHISE_CODE"] == "AAA"
    assert lots[1]["BIDDING_FRANCHISES"] == 2 and lots[1]["IS_CONTESTED"]
    assert float(lots[1]["PRICE_TO_RESERVE_RATIO"]) == 3.0
    assert lots[2]["OUTCOME"] == "UNSOLD" and lots[2]["FINAL_PRICE_PAISE"] is None
    assert lots[2]["BID_COUNT"] == 0 and not lots[2]["IS_CONTESTED"]
    assert lots[3]["OUTCOME"] is None and lots[3]["PRICE_TO_RESERVE_RATIO"] is None

    dec = {r["LOT_ID"]: r for r in first["CFAI_DECISION_OUTCOMES"]}
    assert len(first["CFAI_DECISION_OUTCOMES"]) == 3  # one row per decision, no fan-out
    assert dec[L1]["DECISION_ALIGNMENT"] == "BID_SOLD_ELSEWHERE"
    assert dec[L1]["PRICE_MINUS_PREDICTED_VALUATION_PAISE"] == 50
    assert dec[L1]["PRICE_WITHIN_PREDICTED_MAX"] is False
    assert dec[L1]["OBSERVED_WON_LOT"] is False
    assert dec[L2]["DECISION_ALIGNMENT"] == "PASSED_NOT_SOLD"
    assert dec[L2]["PRICE_MINUS_PREDICTED_VALUATION_PAISE"] is None
    assert dec[L3]["DECISION_ALIGNMENT"] == "NO_RESULT" and dec[L3]["OBSERVED_WON_LOT"] is None

    (prof,) = first["CFAI_PROFILE_SUMMARY"]
    assert (prof["DECISIONS"], prof["BID_DECISIONS"], prof["PASS_DECISIONS"]) == (3, 2, 1)
    assert (prof["ACCEPTED_BIDS"], prof["UNACCEPTED_BIDS"], prof["LOTS_WON"]) == (1, 1, 0)
    assert prof["VALUATION_ERROR_SAMPLES"] == 1 and prof["MEAN_ABS_VALUATION_ERROR_PAISE"] == 50

    (kpi,) = first["CFAI_AUCTION_KPIS"]
    assert (kpi["LOTS"], kpi["SOLD_LOTS"], kpi["UNSOLD_LOTS"], kpi["LOTS_WITHOUT_RESULT"]) == (
        3,
        1,
        1,
        1,
    )
    assert kpi["TOTAL_SPEND_PAISE"] == 300 and kpi["BIDS"] == 2
    assert float(kpi["HUMAN_BID_SHARE"]) == 0.5 and kpi["DURATION_SECONDS"] == 1800
    assert (kpi["PARTICIPANTS"], kpi["HUMAN_PARTICIPANTS"], kpi["CFAI_DECISIONS"]) == (2, 1, 3)
