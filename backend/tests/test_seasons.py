"""Phase 3.1 multi-season tests against PostgreSQL 16.

Isolation tests need a second season with data. No real 2022 or 2023 data is imported, so the
`fixture_seasons` fixture inserts clearly labelled TEST-ONLY rows (source code test_fixture_*,
players named "Test Fixture ...") and deletes them after each test. They never reach the
committed dataset or the development database.
"""

import hashlib
import uuid
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from alembic.script import ScriptDirectory
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import IntegrityError

from alembic import command
from app.auctions import rules, service
from app.auctions.models import (
    Auction,
    AuctionFranchiseBalance,
    AuctionLot,
    AuctionParticipant,
    AuctionRuleset,
)
from app.auctions.rules import (
    CRORE,
    IPL_2026_MINI_HISTORICAL_V1,
    LAKH,
    OFFICIAL,
    Ruleset,
    resolve_ruleset,
)
from app.catalog.models import (
    Franchise,
    FranchiseSeason,
    HistoricalAuctionEvent,
    Player,
    PlayerAuctionRecord,
    Season,
)
from app.core.clock import utc_now
from app.core.errors import AppError
from app.db.session import get_engine
from app.provenance.models import DatasetVersion, DataSource
from app.users.models import User
from tests.conftest import _alembic_config, bearer, register

pytestmark = pytest.mark.usefixtures("imported_dataset")

PRESET = "IPL_2026_SIM_ASSUMPTIONS_V1"
VERSIONS = Path(__file__).resolve().parents[1] / "alembic" / "versions"
# LF-normalised SHA-256 of the applied migrations as committed in Phase 3 (2d817e3).
APPLIED_MIGRATIONS = {
    "20261228_0001_initial_auth.py": (
        "7f9da028e8b6d419a991042c143a10a514b9eb74884cea6c715fe460bd18c0c4"
    ),
    "20261228_0002_catalog_history.py": (
        "a0e6507dba83a97f16867829d9815b86dc713368bb5f535165e9412cec62fcf9"
    ),
    "20261228_0003_auction_engine.py": (
        "651cb84de6f9e806a8ed7b081acec63ce9131e6d8dcfdc7bd392f98e3cd449ed"
    ),
}
FIXTURE_PURSE = {2022: 90 * CRORE, 2023: 95 * CRORE}  # test-only values, not IPL figures
FIXTURE_FRANCHISES_2023 = ("CSK", "MI")


# Helpers ---------------------------------------------------------------------------------------


def new_user(client, name: str) -> str:
    r = register(client, email=f"{name}@example.com", display_name=f"Owner {name}")
    assert r.status_code == 201, r.text
    return r.json()["access_token"]


def create(client, token, **body):
    body = {"name": "Season Test", **body}
    return client.post("/api/v1/auctions", json=body, headers=bearer(token))


def host_user(db, email: str = "host@example.com") -> User:
    return db.scalar(select(User).where(User.email == email))


def full_ruleset(year: int, code: str) -> Ruleset:
    """TEST-ONLY: the 2026 rule values relabelled for a fixture season so it can lock."""
    values = dict(rules.SIMULATION_ASSUMPTIONS_V1)
    out = []
    for r in IPL_2026_MINI_HISTORICAL_V1.rules:
        value = r.value if r.value is not None else values.get(r.key, r.value)
        if r.key == "total_purse":
            value = FIXTURE_PURSE[year]
        out.append(replace(r, value=value, status=OFFICIAL, effective_season=year))
    return Ruleset(code=code, version=1, season=year, title=f"TEST-ONLY {year}", rules=tuple(out))


def _wipe_auctions(conn) -> None:
    conn.execute(text("ALTER TABLE auction_bids DISABLE TRIGGER auction_bids_no_truncate"))
    conn.execute(text("UPDATE auctions SET current_lot_id = NULL"))
    conn.execute(
        text(
            "TRUNCATE auction_events, auction_results, auction_bid_rejections, auction_bids, "
            "auction_squad_entries, auction_franchise_balances, auction_lots, "
            "auction_participants, auctions RESTART IDENTITY CASCADE"
        )
    )
    conn.execute(text("ALTER TABLE auction_bids ENABLE TRIGGER auction_bids_no_truncate"))


@pytest.fixture
def fixture_seasons(db):
    """TEST-ONLY data for 2022 (all ten franchises) and 2023 (CSK and MI only)."""
    now = datetime.now(UTC)
    src = DataSource(
        code="test_fixture_source",
        title="TEST-ONLY fixture source",
        publisher="Auction Gamer test suite",
        url="https://example.invalid/test-fixture",
        source_kind="secondary",
        content_type="text/plain",
        retrieved_at=now,
    )
    db.add(src)
    db.flush()
    franchises = {f.code: f for f in db.scalars(select(Franchise))}
    # A real 2026 player who also gets a TEST-ONLY 2022 record with a different reserve.
    shared = db.scalar(
        select(Player)
        .join(PlayerAuctionRecord, PlayerAuctionRecord.player_id == Player.id)
        .join(HistoricalAuctionEvent, HistoricalAuctionEvent.id == PlayerAuctionRecord.event_id)
        .where(HistoricalAuctionEvent.season_year == 2026)
        .order_by(PlayerAuctionRecord.reserve_price_paise.desc(), Player.full_name)
        .limit(1)
    )
    out = {"shared_player": shared, "events": {}, "players": {}}
    for year in (2022, 2023):
        version = DatasetVersion(
            code=f"test-fixture-{year}",
            manifest_sha256=hashlib.sha256(f"test-fixture-{year}".encode()).hexdigest(),
            season_year=year,
            file_manifest={},
        )
        db.add(version)
        db.flush()
        codes = franchises if year == 2022 else FIXTURE_FRANCHISES_2023
        for code in codes:
            db.add(
                FranchiseSeason(
                    franchise_id=franchises[code].id,
                    season_year=year,
                    retained_player_count=0,
                    retained_overseas_count=0,
                    retained_spend_paise=0,
                    remaining_purse_paise=FIXTURE_PURSE[year],
                    total_purse_paise=FIXTURE_PURSE[year],
                    source_id=src.id,
                    dataset_version_id=version.id,
                    verification_status="unverified",
                    notes="TEST-ONLY fixture",
                )
            )
        event = HistoricalAuctionEvent(
            code=f"TEST_{year}_FIXTURE",
            season_year=year,
            auction_type="MEGA" if year == 2022 else "MINI",
            held_on=date(year, 1, 1),
            source_id=src.id,
            dataset_version_id=version.id,
        )
        db.add(event)
        db.flush()
        players = [
            Player(
                full_name=f"Test Fixture {year} Player {n}",
                normalized_name=f"test fixture {year} player {n}",
                is_overseas=n == 2,
                verification_status="unverified",
            )
            for n in (1, 2)
        ]
        db.add_all(players)
        db.flush()
        pool = players + ([shared] if year == 2022 else [])
        for n, player in enumerate(pool, start=1):
            db.add(
                PlayerAuctionRecord(
                    event_id=event.id,
                    player_id=player.id,
                    list_sr_no=n,
                    reserve_price_paise=(20 + n) * LAKH,
                    outcome="UNSOLD",
                    registration_source_id=src.id,
                    outcome_source_id=src.id,
                    outcome_basis="test_fixture",
                    dataset_version_id=version.id,
                    verification_status="unverified",
                )
            )
        out["events"][year] = event
        out["players"][year] = players
    db.commit()
    yield out
    db.rollback()
    with get_engine().begin() as conn:
        _wipe_auctions(conn)
    db.execute(delete(AuctionRuleset).where(AuctionRuleset.season_year.in_((2022, 2023))))
    db.execute(
        delete(PlayerAuctionRecord).where(
            PlayerAuctionRecord.event_id.in_([e.id for e in out["events"].values()])
        )
    )
    db.execute(
        delete(HistoricalAuctionEvent).where(HistoricalAuctionEvent.code.like("TEST_%_FIXTURE"))
    )
    db.execute(delete(FranchiseSeason).where(FranchiseSeason.season_year.in_((2022, 2023))))
    db.execute(delete(Player).where(Player.full_name.like("Test Fixture %")))
    db.execute(delete(DatasetVersion).where(DatasetVersion.code.like("test-fixture-%")))
    db.execute(delete(DataSource).where(DataSource.code == "test_fixture_source"))
    db.commit()


@pytest.fixture
def playable_fixture_rulesets(monkeypatch):
    """Register TEST-ONLY complete rulesets for the fixture seasons (removed afterwards)."""
    added = {
        2022: full_ruleset(2022, "TEST_2022_FIXTURE"),
        2023: full_ruleset(2023, "TEST_2023_FIXTURE"),
    }
    for r in added.values():
        monkeypatch.setitem(rules.RULESETS, (r.code, r.version), r)
    return added


def seat_all_and_lock(db, auction_id: uuid.UUID, host: User) -> None:
    now = utc_now()
    service.fill_with_ai(db, auction_id, host, now)
    service.lock(db, auction_id, host, now)
    db.commit()


# Migration -------------------------------------------------------------------------------------


def _head() -> str:
    return ScriptDirectory.from_config(_alembic_config()).get_current_head()


def test_migration_0004_applied(db):
    applied = db.scalar(text("SELECT version_num FROM alembic_version"))
    assert applied == _head()
    script = ScriptDirectory.from_config(_alembic_config())
    chain = [r.revision for r in script.walk_revisions("base", applied)]
    assert "0004_multi_season" in chain


def test_applied_migrations_untouched():
    for name, expected in APPLIED_MIGRATIONS.items():
        content = (VERSIONS / name).read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(content).hexdigest() == expected, name


def test_registry_seeded_for_2022_to_2027(db):
    rows = {s.year: s for s in db.scalars(select(Season))}
    assert sorted(rows) == [2022, 2023, 2024, 2025, 2026, 2027]
    assert {y: rows[y].auction_format for y in rows} == {
        2022: "MEGA",
        2023: "MINI",
        2024: "MINI",
        2025: "MEGA",
        2026: "MINI",
        2027: "UNKNOWN",
    }
    # Only formats an official page states are marked verified.
    assert rows[2023].format_verification == rows[2024].format_verification == "INFERRED"
    assert rows[2022].format_verification == rows[2025].format_verification == "VERIFIED_OFFICIAL"
    assert rows[2026].data_status == "PARTIALLY_VERIFIED"
    assert rows[2025].data_status == "PARTIALLY_VERIFIED"  # imported in Phase 3.2
    assert rows[2027].data_status == "CONFIGURABLE"


def test_2027_has_no_fabricated_records(db):
    for model, column in (
        (FranchiseSeason, FranchiseSeason.season_year),
        (HistoricalAuctionEvent, HistoricalAuctionEvent.season_year),
        (DatasetVersion, DatasetVersion.season_year),
    ):
        assert db.scalar(select(func.count()).select_from(model).where(column == 2027)) == 0
    ruleset = resolve_ruleset(2027, None, None)
    assert all(r.value is None and r.status == "UNCONFIRMED" for r in ruleset.rules)


def test_auction_without_season_stays_2026(client, db):
    host = new_user(client, "host")
    r = create(
        client, host, rule_mode="SIMULATION", assumption_preset=PRESET, host_franchise_code="CSK"
    )
    assert r.status_code == 201, r.text
    state = r.json()
    assert state["auction"]["season_year"] == 2026
    assert state["auction"]["ruleset"] == {"code": "IPL_2026_MINI_HISTORICAL", "version": 1}
    aid = uuid.UUID(state["auction"]["id"])
    seat_all_and_lock(db, aid, host_user(db))
    event = db.scalar(
        select(HistoricalAuctionEvent).where(HistoricalAuctionEvent.code == "IPL_2026_MINI")
    )
    assert set(
        db.scalars(select(AuctionLot.historical_event_id).where(AuctionLot.auction_id == aid))
    ) == {event.id}
    assert set(
        db.scalars(
            select(AuctionParticipant.season_year).where(AuctionParticipant.auction_id == aid)
        )
    ) == {2026}
    assert set(
        db.scalars(
            select(AuctionFranchiseBalance.season_year).where(
                AuctionFranchiseBalance.auction_id == aid
            )
        )
    ) == {2026}


def test_downgrade_and_upgrade_preserve_existing_auction(client, db):
    host = new_user(client, "host")
    aid = uuid.UUID(
        create(client, host, assumption_preset=PRESET, host_franchise_code="CSK").json()["auction"][
            "id"
        ]
    )
    seat_all_and_lock(db, aid, host_user(db))
    probe = text(
        "SELECT (SELECT count(*) FROM auction_lots WHERE auction_id = :a), "
        "(SELECT count(*) FROM auction_participants WHERE auction_id = :a), "
        "(SELECT sum(remaining_purse_paise) FROM auction_franchise_balances "
        "WHERE auction_id = :a), "
        "(SELECT md5(effective_rules::text) FROM auctions WHERE id = :a)"
    )
    before = db.execute(probe, {"a": aid}).one()
    db.close()
    get_engine().dispose()
    cfg = _alembic_config()
    command.downgrade(cfg, "0003_auction_engine")
    command.upgrade(cfg, "head")
    get_engine().dispose()
    assert db.execute(probe, {"a": aid}).one() == before
    assert db.scalar(text("SELECT version_num FROM alembic_version")) == _head()
    assert db.scalar(select(func.count()).select_from(Season)) == 6


# Season isolation ------------------------------------------------------------------------------


def test_2022_auction_cannot_use_2023_players(
    client, db, fixture_seasons, playable_fixture_rulesets
):
    host = new_user(client, "host")
    r = create(
        client, host, season_year=2022, ruleset_code="TEST_2022_FIXTURE", host_franchise_code="CSK"
    )
    assert r.status_code == 201, r.text
    aid = uuid.UUID(r.json()["auction"]["id"])
    seat_all_and_lock(db, aid, host_user(db))
    event_2022 = fixture_seasons["events"][2022]
    lots = db.scalars(select(AuctionLot).where(AuctionLot.auction_id == aid)).all()
    assert len(lots) == 3 and {lot.historical_event_id for lot in lots} == {event_2022.id}
    rec_2023 = db.scalar(
        select(PlayerAuctionRecord).where(
            PlayerAuctionRecord.event_id == fixture_seasons["events"][2023].id
        )
    )
    db.add(
        AuctionLot(
            auction_id=aid,
            historical_event_id=event_2022.id,
            lot_number=99,
            round=1,
            player_id=rec_2023.player_id,
            player_auction_record_id=rec_2023.id,
            reserve_price_paise=rec_2023.reserve_price_paise,
            is_overseas=False,
            status="QUEUED",
            bid_count=0,
            version=0,
        )
    )
    with pytest.raises(IntegrityError, match="fk_auction_lots_record_same_event"):
        db.flush()
    db.rollback()
    # Claiming the 2023 event for the lot breaks the auction-to-event link instead.
    db.add(
        AuctionLot(
            auction_id=aid,
            historical_event_id=rec_2023.event_id,
            lot_number=99,
            round=1,
            player_id=rec_2023.player_id,
            player_auction_record_id=rec_2023.id,
            reserve_price_paise=rec_2023.reserve_price_paise,
            is_overseas=False,
            status="QUEUED",
            bid_count=0,
            version=0,
        )
    )
    with pytest.raises(IntegrityError, match="fk_auction_lots_auction_event"):
        db.flush()
    db.rollback()


def test_2023_auction_cannot_seat_franchise_outside_season(
    client, db, fixture_seasons, playable_fixture_rulesets
):
    host = new_user(client, "host")
    r = create(
        client, host, season_year=2023, ruleset_code="TEST_2023_FIXTURE", host_franchise_code="RCB"
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "FRANCHISE_NOT_IN_SEASON"
    r = create(
        client, host, season_year=2023, ruleset_code="TEST_2023_FIXTURE", host_franchise_code="CSK"
    )
    assert r.status_code == 201, r.text
    aid = uuid.UUID(r.json()["auction"]["id"])
    added = service.fill_with_ai(db, aid, host_user(db), utc_now())
    db.commit()
    seated = {db.get(Franchise, p.franchise_id).code for p in added}
    assert seated == {"MI"}  # only franchises with a 2023 record
    rcb = db.scalar(select(Franchise).where(Franchise.code == "RCB"))
    db.add(
        AuctionParticipant(
            auction_id=aid,
            season_year=2023,
            seat_number=9,
            franchise_id=rcb.id,
            participant_type="AI",
            joined_at=utc_now(),
        )
    )
    with pytest.raises(IntegrityError, match="fk_auction_participants_franchise_season"):
        db.flush()
    db.rollback()
    db.add(
        AuctionParticipant(
            auction_id=aid,
            season_year=2026,
            seat_number=9,
            franchise_id=rcb.id,
            participant_type="AI",
            joined_at=utc_now(),
        )
    )
    with pytest.raises(IntegrityError, match="fk_auction_participants_auction_season"):
        db.flush()
    db.rollback()


def test_2025_ruleset_cannot_apply_to_2026_auction(client, db):
    host = new_user(client, "host")
    r = create(
        client, host, season_year=2026, ruleset_code="IPL_2025_MEGA", assumption_preset=PRESET
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "RULESET_SEASON_MISMATCH"
    aid = uuid.UUID(create(client, host, assumption_preset=PRESET).json()["auction"]["id"])
    row_2025 = service.ensure_ruleset_row(db, resolve_ruleset(2025, None, None))
    db.commit()
    with pytest.raises(IntegrityError, match="fk_auctions_ruleset_same_season"):
        db.execute(update(Auction).where(Auction.id == aid).values(ruleset_id=row_2025.id))
    db.rollback()


def test_new_ruleset_version_does_not_change_existing_auction(client, db, monkeypatch):
    host = new_user(client, "host")
    old = create(client, host, assumption_preset=PRESET).json()["auction"]
    old_row = db.get(Auction, uuid.UUID(old["id"]))
    frozen_rules, frozen_ruleset = dict(old_row.effective_rules), old_row.ruleset_id
    v2 = replace(IPL_2026_MINI_HISTORICAL_V1, version=2, title="TEST-ONLY v2")
    monkeypatch.setitem(rules.RULESETS, (v2.code, 2), v2)
    try:
        new = create(client, host, assumption_preset=PRESET).json()["auction"]
        assert new["ruleset"] == {"code": "IPL_2026_MINI_HISTORICAL", "version": 2}
        db.expire_all()
        old_row = db.get(Auction, uuid.UUID(old["id"]))
        assert old_row.effective_rules == frozen_rules and old_row.ruleset_id == frozen_ruleset
        state = client.get(f"/api/v1/auctions/{old['id']}/state", headers=bearer(host)).json()
        assert state["auction"]["ruleset"]["version"] == 1
        pinned = create(client, host, ruleset_version=1, assumption_preset=PRESET).json()["auction"]
        assert pinned["ruleset"]["version"] == 1
    finally:
        db.rollback()  # release this session's snapshot before truncating
        with get_engine().begin() as conn:
            _wipe_auctions(conn)
        db.execute(delete(AuctionRuleset).where(AuctionRuleset.sha256 == v2.sha256()))
        db.commit()


def test_reserve_and_purse_are_season_specific(
    client, db, fixture_seasons, playable_fixture_rulesets
):
    shared = fixture_seasons["shared_player"]
    reserve_2026 = db.scalar(
        select(PlayerAuctionRecord.reserve_price_paise)
        .join(HistoricalAuctionEvent, HistoricalAuctionEvent.id == PlayerAuctionRecord.event_id)
        .where(
            PlayerAuctionRecord.player_id == shared.id, HistoricalAuctionEvent.season_year == 2026
        )
    )
    host = new_user(client, "host")
    a2022 = uuid.UUID(
        create(
            client,
            host,
            season_year=2022,
            ruleset_code="TEST_2022_FIXTURE",
            host_franchise_code="CSK",
        ).json()["auction"]["id"]
    )
    seat_all_and_lock(db, a2022, host_user(db))
    a2026 = uuid.UUID(
        create(client, host, assumption_preset=PRESET, host_franchise_code="CSK").json()["auction"][
            "id"
        ]
    )
    seat_all_and_lock(db, a2026, host_user(db))

    def lot_reserve(aid):
        return db.scalar(
            select(AuctionLot.reserve_price_paise).where(
                AuctionLot.auction_id == aid, AuctionLot.player_id == shared.id
            )
        )

    assert lot_reserve(a2022) == 23 * LAKH != reserve_2026
    assert lot_reserve(a2026) == reserve_2026
    purses = lambda aid: set(  # noqa: E731
        db.scalars(
            select(AuctionFranchiseBalance.starting_purse_paise).where(
                AuctionFranchiseBalance.auction_id == aid
            )
        )
    )
    assert purses(a2022) == {FIXTURE_PURSE[2022]}
    assert FIXTURE_PURSE[2022] not in purses(a2026)
    fs_2026 = db.scalars(
        select(FranchiseSeason.remaining_purse_paise).where(FranchiseSeason.season_year == 2026)
    )
    assert purses(a2026) == set(fs_2026)


def test_historical_results_do_not_leak_between_seasons(client, fixture_seasons):
    token = new_user(client, "viewer")
    r2022 = client.get(
        "/api/v1/seasons/2022/auction/results?page_size=100", headers=bearer(token)
    ).json()
    assert r2022["total"] == 3
    r2026 = client.get("/api/v1/seasons/2026/auction/overview", headers=bearer(token)).json()
    names = {
        i["player"]["full_name"]
        for i in client.get(
            "/api/v1/seasons/2026/players?page_size=100&q=Test Fixture", headers=bearer(token)
        ).json()["items"]
    }
    assert names == set()
    assert r2026["season_year"] == 2026


# Mode validation -------------------------------------------------------------------------------


def test_historical_mode_rejects_missing_essential_rules(client):
    host = new_user(client, "host")
    for year in (2022, 2026, 2027):
        r = create(client, host, season_year=year, auction_mode="HISTORICAL")
        assert r.status_code == 422, (year, r.text)
        assert r.json()["error"]["code"] == "RULES_UNVERIFIED"


def test_historical_mode_rejects_unverified_season_data(
    client, db, fixture_seasons, playable_fixture_rulesets
):
    host = new_user(client, "host")
    # The TEST-ONLY 2023 ruleset is fully confirmed, but the season format is only INFERRED
    # and its data is NOT_IMPORTED, so historical mode must still refuse.
    r = create(
        client, host, season_year=2023, ruleset_code="TEST_2023_FIXTURE", auction_mode="HISTORICAL"
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "HISTORICAL_DATA_UNVERIFIED"
    detail = r.json()["error"]["message"]
    assert "INFERRED" in detail and "NOT_IMPORTED" in detail
    assert db.scalar(select(func.count()).select_from(Auction)) == 0


def test_simulation_mode_accepts_labelled_defaults(client):
    host = new_user(client, "host")
    r = create(
        client,
        host,
        season_year=2026,
        auction_mode="SIMULATION",
        assumption_preset=PRESET,
        host_franchise_code="CSK",
    )
    assert r.status_code == 201, r.text
    state = r.json()
    assert state["auction"]["rule_mode"] == "SIMULATION"
    assert state["auction"]["historically_accurate"] is False
    assert state["auction"]["result_type"] == "SIMULATED"
    statuses = {rule["key"]: rule["status"] for rule in state["rules"]}
    assert statuses["bid_increment_ladder"] == "SIMULATION_ASSUMPTION"
    assert statuses["total_purse"] == "OFFICIAL"
    results = client.get(
        f"/api/v1/auctions/{state['auction']['id']}/results", headers=bearer(host)
    ).json()
    assert results["result_type"] == "SIMULATED" and results["season_year"] == 2026


def test_preset_is_season_bound(client, fixture_seasons):
    host = new_user(client, "host")
    r = create(client, host, season_year=2022, assumption_preset=PRESET)
    assert r.status_code == 422 and r.json()["error"]["code"] == "PRESET_SEASON_MISMATCH"


def test_2027_is_configurable_but_not_playable(client, db):
    host = new_user(client, "host")
    r = create(client, host, season_year=2027)
    assert r.status_code == 409 and r.json()["error"]["code"] == "SEASON_DATA_UNAVAILABLE"
    assert db.scalar(select(func.count()).select_from(Auction)) == 0
    e = client.get("/api/v1/seasons/2027/eligibility", headers=bearer(host)).json()
    assert e["historical"]["eligible"] is False and e["simulation"]["eligible"] is False
    assert {b["code"] for b in e["simulation"]["blockers"]} == {
        "NO_PLAYER_POOL",
        "NO_FRANCHISE_RECORDS",
        "RULES_MISSING_NOT_CONFIGURABLE",
    }


def test_mode_aliases_must_agree(client):
    host = new_user(client, "host")
    r = create(client, host, rule_mode="SIMULATION", auction_mode="HISTORICAL")
    assert r.status_code == 422


def test_service_rejects_unknown_season(db):
    with pytest.raises(AppError) as exc:
        service.create_auction(
            db, None, "x", "SIMULATION", None, {}, None, utc_now(), season_year=2019
        )  # type: ignore[arg-type]
    assert exc.value.code == "SEASON_NOT_FOUND"


# API -------------------------------------------------------------------------------------------


def test_season_endpoints_require_auth(client):
    for path in (
        "/api/v1/seasons",
        "/api/v1/seasons/2026",
        "/api/v1/seasons/2026/rules",
        "/api/v1/seasons/2026/eligibility",
    ):
        assert client.get(path).status_code == 401, path


def test_season_listing(client):
    token = new_user(client, "viewer")
    rows = client.get("/api/v1/seasons", headers=bearer(token)).json()
    assert [s["year"] for s in rows] == [2027, 2026, 2025, 2024, 2023, 2022]
    by_year = {s["year"]: s for s in rows}
    assert by_year[2026]["availability"] == "SIMULATION_ONLY"
    assert by_year[2026]["simulation_eligible"] and not by_year[2026]["historical_eligible"]
    assert by_year[2026]["franchise_count"] == 10 and by_year[2026]["has_auction"]
    # 2025 has official data but cannot run: retained names and three rules are missing.
    assert by_year[2025]["availability"] == "PARTIALLY_CONFIGURED"
    assert not by_year[2025]["simulation_eligible"] and by_year[2025]["franchise_count"] == 10
    for year in (2022, 2023, 2024, 2027):
        assert by_year[year]["availability"] == "NOT_YET_CONFIGURED"
        assert by_year[year]["franchise_count"] == 0


def test_season_detail_rules_and_eligibility(client):
    token = new_user(client, "viewer")
    d = client.get("/api/v1/seasons/2026", headers=bearer(token)).json()
    assert d["auction_format"] == "MINI" and d["eligibility"]["data"]["auction_list_count"] == 369
    codes = {b["code"] for b in d["eligibility"]["historical"]["blockers"]}
    assert codes == {"RULES_MISSING", "RULES_UNVERIFIED"}
    assert d["eligibility"]["simulation"]["available_presets"] == [PRESET]
    assert "bid_increment_ladder" in d["eligibility"]["simulation"]["assumptions_required"]
    rules_2026 = client.get("/api/v1/seasons/2026/rules", headers=bearer(token)).json()
    assert (
        rules_2026["current"] == 1
        and rules_2026["versions"][0]["sha256"] == IPL_2026_MINI_HISTORICAL_V1.sha256()
    )
    assert rules_2026["versions"][0]["verification_status"] == "PARTIALLY_VERIFIED"
    rules_2025 = client.get("/api/v1/seasons/2025/rules", headers=bearer(token)).json()
    assert [v["version"] for v in rules_2025["versions"]] == [1, 2]
    purse = next(r for r in rules_2025["versions"][-1]["rules"] if r["key"] == "total_purse")
    assert purse["value"] == 120 * CRORE and purse["status"] == "OFFICIAL"
    assert rules_2025["simulation_presets"] == {}
    assert client.get("/api/v1/seasons/2019", headers=bearer(token)).status_code == 404
    assert client.get("/api/v1/seasons/1999/rules", headers=bearer(token)).status_code == 422


def test_season_catalogue_endpoints(client):
    token = new_user(client, "viewer")
    assert client.get("/api/v1/seasons/2027/franchises", headers=bearer(token)).json() == []
    assert client.get("/api/v1/seasons/2027/players", headers=bearer(token)).json()["total"] == 0
    assert (
        client.get("/api/v1/seasons/2027/auction/overview", headers=bearer(token)).status_code
        == 404
    )
    # Defaults use the newest season that has data, never the empty 2027 registry row.
    default = client.get("/api/v1/players?page_size=1", headers=bearer(token)).json()
    explicit = client.get("/api/v1/players?page_size=1&season=2026", headers=bearer(token)).json()
    assert default["total"] == explicit["total"] > 0
    detail = client.get("/api/v1/franchises/CSK", headers=bearer(token)).json()
    assert detail["season_year"] == 2026


def test_auction_creation_for_fixture_seasons(client, fixture_seasons, playable_fixture_rulesets):
    host = new_user(client, "host")
    for year, code in ((2022, "TEST_2022_FIXTURE"), (2023, "TEST_2023_FIXTURE")):
        r = create(client, host, season_year=year, ruleset_code=code, host_franchise_code="CSK")
        assert r.status_code == 201, r.text
        assert r.json()["auction"]["season_year"] == year
    r = create(client, host, season_year=2019)
    assert r.status_code == 404 and r.json()["error"]["code"] == "SEASON_NOT_FOUND"
    assert create(client, host, season_year=1999).status_code == 422
