"""Phase 3.2 IPL 2025 dataset tests against PostgreSQL 16.

The 2025 data comes only from official sources. These tests check that it reconciles exactly
and stays separate from 2026. They also check that the gaps in the sources (unnamed retained
players and three unsourced rules) block auctions explicitly instead of being filled in.
"""

from collections import Counter, defaultdict

import pytest
from sqlalchemy import func, select

from app.auctions.models import Auction
from app.auctions.rules import RULESETS, resolve_ruleset
from app.catalog.models import (
    FranchiseSeason,
    FranchiseSeasonRoster,
    HistoricalAuctionEvent,
    PlayerAuctionRecord,
)
from app.data_import.importers.ipl_2025 import run_import
from app.data_import.parsers.auction_list_pdf_2025 import parse_line
from app.data_import.validators.dataset_2025 import load_dataset
from app.provenance.models import SourceConflict
from tests.conftest import DATA_DIR_2025, bearer, register

pytestmark = pytest.mark.usefixtures("imported_dataset")


def event(db, year):
    return db.scalar(
        select(HistoricalAuctionEvent).where(HistoricalAuctionEvent.season_year == year)
    )


def test_committed_2025_csvs_validate():
    report = load_dataset(DATA_DIR_2025).report
    assert report.ok, report.errors
    statuses = Counter(c.status for c in report.checks)
    assert statuses["fail"] == 0
    # The announcement (15.11.24) counts 574 players; the later list PDF (19.11.24) has 577.
    assert {c.name for c in report.checks if c.status == "documented_conflict"} == {
        "list_count_published",
        "list_reserve_30_published",
        "list_reserve_200_published",
    }


def test_2025_import_counts_and_money(db):
    ev = event(db, 2025)
    assert ev.code == "IPL_2025_MEGA" and ev.auction_type == "MEGA"
    records = db.scalars(
        select(PlayerAuctionRecord).where(PlayerAuctionRecord.event_id == ev.id)
    ).all()
    assert len(records) == 577
    assert Counter(r.outcome for r in records) == {"SOLD": 182, "UNSOLD": 395}
    assert sum(r.final_price_paise or 0 for r in records) == 639_150_000_000  # published total
    spent = defaultdict(int)
    for r in records:
        if r.outcome == "SOLD":
            spent[r.buyer_franchise_id] += r.final_price_paise
    seasons = db.scalars(select(FranchiseSeason).where(FranchiseSeason.season_year == 2025)).all()
    assert len(seasons) == 10
    for fs in seasons:
        assert fs.total_purse_paise == 120 * 1_000_000_000
        assert fs.retained_spend_paise + fs.remaining_purse_paise == fs.total_purse_paise
        assert fs.remaining_purse_paise - spent[fs.franchise_id] == fs.post_auction_purse_paise
        assert 0 <= fs.retained_player_count <= 6  # six retentions or RTMs, per the regulations


def test_2025_import_is_idempotent(db):
    report = run_import(db, DATA_DIR_2025)
    assert report.status == "succeeded"
    assert all(s.created == 0 for s in report.stats.values())
    # Only cross-season player attributes can differ (for example a role recorded differently
    # in 2025 and 2026). They are reported for review and never overwritten.
    assert {d["entity"] for d in report.differences} <= {"players"}


def test_2025_retained_names_are_not_invented(db):
    named = db.scalar(
        select(func.count()).where(
            FranchiseSeasonRoster.season_year == 2025,
            FranchiseSeasonRoster.acquisition_type.in_(("RETAINED", "TRADE")),
        )
    )
    assert named == 0
    gap = db.scalar(
        select(SourceConflict).where(
            SourceConflict.season_year == 2025, SourceConflict.field == "retained_player_names"
        )
    )
    assert gap is not None and gap.status == "open"


def test_players_link_across_seasons_with_independent_records(db):
    e25, e26 = event(db, 2025), event(db, 2026)
    both = (
        db.execute(
            select(PlayerAuctionRecord.player_id)
            .where(PlayerAuctionRecord.event_id.in_((e25.id, e26.id)))
            .group_by(PlayerAuctionRecord.player_id)
            .having(func.count(func.distinct(PlayerAuctionRecord.event_id)) == 2)
        )
        .scalars()
        .all()
    )
    assert len(both) > 0  # same people, one identity each
    differing = 0
    for pid in both:
        r25 = db.scalar(
            select(PlayerAuctionRecord).where(
                PlayerAuctionRecord.event_id == e25.id, PlayerAuctionRecord.player_id == pid
            )
        )
        r26 = db.scalar(
            select(PlayerAuctionRecord).where(
                PlayerAuctionRecord.event_id == e26.id, PlayerAuctionRecord.player_id == pid
            )
        )
        assert r25.id != r26.id
        differing += r25.reserve_price_paise != r26.reserve_price_paise
    assert differing > 0  # season-specific reserves stay separate


def test_2025_eligibility_names_every_gap(client):
    r = register(client, email="viewer@example.com", display_name="Viewer")
    token = r.json()["access_token"]
    e = client.get("/api/v1/seasons/2025/eligibility", headers=bearer(token)).json()
    assert e["ruleset"] == {"code": "IPL_2025_MEGA", "version": 2}
    assert e["data"]["auction_list_count"] == 577 and e["data"]["retained_named"] == 0
    blockers = {b["code"]: b["detail"] for b in e["simulation"]["blockers"]}
    assert set(blockers) == {"RETAINED_PLAYERS_UNNAMED", "RULES_MISSING_NOT_CONFIGURABLE"}
    for key in ("squad_max", "overseas_squad_max", "no_overspend"):
        assert key in blockers["RULES_MISSING_NOT_CONFIGURABLE"]
    assert e["historical"]["eligible"] is False


def test_2025_auction_is_refused_not_faked(client, db):
    token = register(client, email="host@example.com", display_name="Host").json()["access_token"]
    r = client.post(
        "/api/v1/auctions", json={"name": "Mega replay", "season_year": 2025}, headers=bearer(token)
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "SEASON_DATA_INCOMPLETE"
    assert db.scalar(select(func.count()).select_from(Auction)) == 0


def test_2025_ruleset_versions_are_immutable():
    v1, v2 = RULESETS[("IPL_2025_MEGA", 1)], RULESETS[("IPL_2025_MEGA", 2)]
    assert resolve_ruleset(2025, None, None) is v2
    assert resolve_ruleset(2025, None, 1) is v1
    assert dict((r.key, r.value) for r in v1.rules)["player_pool"] is None
    assert dict((r.key, r.value) for r in v2.rules)["player_pool"] is not None
    assert v1.sha256() != v2.sha256()


def test_2025_parser_rejects_unpublished_reserve_prices():
    good = (
        "3 1 M1 Rishabh Pant India DDCA 04/10/1997 27 BATTER LHB RIGHT ARM Off Spin "
        "37 31 76 111 DC DC 13 Capped 200 DC"
    )
    row = parse_line(good)
    assert (row.reserve_price_lakh, row.rtm_franchise_code, row.team_2024_code) == (200, "DC", "DC")
    with pytest.raises(ValueError, match="not a published bracket"):
        parse_line(good.replace("Capped 200 DC", "Capped 12"))
