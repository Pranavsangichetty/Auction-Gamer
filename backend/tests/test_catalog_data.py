"""Dataset content, reconciliation, idempotency and rollback against PostgreSQL."""

import csv
import shutil
from collections import Counter

import pytest
from sqlalchemy import func, select, text

from app.catalog.models import (
    Franchise,
    FranchiseSeason,
    FranchiseSeasonRoster,
    HistoricalAuctionEvent,
    Player,
    PlayerAuctionRecord,
    PlayerIdentityFlag,
    PlayerRelease,
    PlayerSourceKey,
)
from app.data_import.importers import ipl_2026
from app.data_import.importers.ipl_2026 import run_import
from app.data_import.validators.dataset import load_and_validate
from app.db.session import get_engine
from app.provenance.models import DatasetVersion, ImportRun, SourceConflict
from tests.conftest import DATA_DIR

TABLES = [
    Franchise,
    FranchiseSeason,
    Player,
    PlayerSourceKey,
    PlayerAuctionRecord,
    FranchiseSeasonRoster,
    PlayerRelease,
    PlayerIdentityFlag,
    SourceConflict,
    DatasetVersion,
]


def counts(db) -> dict[str, int]:
    return {m.__tablename__: db.scalar(select(func.count()).select_from(m)) for m in TABLES}


def copy_dataset(tmp_path):
    target = tmp_path / "ipl_2026"
    shutil.copytree(DATA_DIR, target)
    return target


def rewrite(path, mutate):
    with path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    rows = mutate(rows)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


# Content -------------------------------------------------------------------------------


def test_all_ten_franchises(db, imported_dataset):
    franchises = db.scalars(select(Franchise).order_by(Franchise.code)).all()
    assert [f.code for f in franchises] == [
        "CSK",
        "DC",
        "GT",
        "KKR",
        "LSG",
        "MI",
        "PBKS",
        "RCB",
        "RR",
        "SRH",
    ]
    assert len({f.name for f in franchises}) == 10
    assert all(
        f.is_active and f.ipl_profile_url.startswith("https://www.iplt20.com/teams/")
        for f in franchises
    )
    assert all(f.logo_asset_ref is None for f in franchises)  # no unlicensed logos
    seasons = Counter(
        fs.franchise_id
        for fs in db.scalars(select(FranchiseSeason).where(FranchiseSeason.season_year == 2026))
    )
    assert set(seasons.values()) == {1} and len(seasons) == 10


def test_retention_counts_and_purse_reconcile(db, imported_dataset):
    rows = db.scalars(select(FranchiseSeason).where(FranchiseSeason.season_year == 2026)).all()
    assert sum(r.retained_player_count for r in rows) == 173
    assert sum(r.retained_overseas_count for r in rows) == 49
    assert sum(r.remaining_purse_paise for r in rows) == 237_550_000_000
    assert sum(r.available_slots for r in rows) == 77
    assert sum(r.available_overseas_slots for r in rows) == 31
    for r in rows:
        assert r.retained_spend_paise + r.remaining_purse_paise == r.total_purse_paise
        assert r.available_slots == 25 - r.retained_player_count
        assert r.available_overseas_slots == 8 - r.retained_overseas_count
    retained = db.scalar(
        select(func.count()).where(
            FranchiseSeasonRoster.season_year == 2026,
            FranchiseSeasonRoster.acquisition_type.in_(("RETAINED", "TRADE")),
        )
    )
    assert retained == 173


def test_post_auction_purse_reconciles_for_every_franchise(db, imported_dataset):
    for fs in db.scalars(select(FranchiseSeason).where(FranchiseSeason.season_year == 2026)):
        spent = db.scalar(
            select(func.coalesce(func.sum(PlayerAuctionRecord.final_price_paise), 0))
            .join(HistoricalAuctionEvent, HistoricalAuctionEvent.id == PlayerAuctionRecord.event_id)
            .where(
                PlayerAuctionRecord.buyer_franchise_id == fs.franchise_id,
                HistoricalAuctionEvent.season_year == 2026,
            )
        )
        squad = db.scalar(
            select(func.count()).where(
                FranchiseSeasonRoster.franchise_id == fs.franchise_id,
                FranchiseSeasonRoster.season_year == 2026,
            )
        )
        assert fs.remaining_purse_paise - spent == fs.post_auction_purse_paise
        assert squad == fs.post_auction_squad_size == 25


def test_retained_and_released_do_not_contradict(db, imported_dataset):
    retained = set(
        db.execute(
            select(FranchiseSeasonRoster.franchise_id, FranchiseSeasonRoster.player_id).where(
                FranchiseSeasonRoster.acquisition_type != "AUCTION"
            )
        ).all()
    )
    released = set(db.execute(select(PlayerRelease.franchise_id, PlayerRelease.player_id)).all())
    assert retained.isdisjoint(released)
    assert db.scalar(select(func.count()).select_from(PlayerRelease)) == 71


def test_traded_player_links_release_and_new_franchise(db, imported_dataset):
    # Official records: Sam Curran released by CSK and retained by RR as a trade (T).
    player = db.scalar(select(Player).where(Player.normalized_name == "sam curran"))
    roster = db.scalars(
        select(FranchiseSeasonRoster).where(
            FranchiseSeasonRoster.player_id == player.id, FranchiseSeasonRoster.season_year == 2026
        )
    ).all()
    release = db.scalars(select(PlayerRelease).where(PlayerRelease.player_id == player.id)).all()
    codes = {f.id: f.code for f in db.scalars(select(Franchise))}
    assert [(codes[r.franchise_id], r.acquisition_type) for r in roster] == [("RR", "TRADE")]
    assert [codes[r.franchise_id] for r in release] == ["CSK"]


def _records_2026():
    return (
        select(PlayerAuctionRecord)
        .join(HistoricalAuctionEvent, HistoricalAuctionEvent.id == PlayerAuctionRecord.event_id)
        .where(HistoricalAuctionEvent.season_year == 2026)
    )


def test_auction_history_and_overseas_classification(db, imported_dataset):
    records = db.scalars(_records_2026()).all()
    assert len(records) == 369
    outcomes = Counter(r.outcome for r in records)
    assert outcomes == {"SOLD": 77, "UNSOLD": 292}
    assert sum(r.final_price_paise or 0 for r in records) == 215_450_000_000
    sold_overseas = db.scalar(
        select(func.count())
        .select_from(PlayerAuctionRecord)
        .join(Player)
        .join(HistoricalAuctionEvent, HistoricalAuctionEvent.id == PlayerAuctionRecord.event_id)
        .where(
            PlayerAuctionRecord.outcome == "SOLD",
            Player.is_overseas.is_(True),
            HistoricalAuctionEvent.season_year == 2026,
        )
    )
    assert sold_overseas == 29
    registered = db.scalars(select(Player).join(PlayerAuctionRecord)).all()
    assert all(p.is_overseas == (p.country != "India") for p in registered)
    assert all(p.date_of_birth is not None for p in registered)
    assert all(r.reserve_price_paise % 10_000_000 == 0 for r in records)  # whole lakh


def test_unsold_outcome_is_marked_inferred(db, imported_dataset):
    unsold = db.scalars(
        select(PlayerAuctionRecord).where(PlayerAuctionRecord.outcome == "UNSOLD")
    ).all()
    assert {r.outcome_basis for r in unsold} == {"absent_from_sold_records"}
    assert {r.verification_status for r in unsold} == {"unverified"}


def test_missing_values_are_null_not_zero(db, imported_dataset):
    kohli = db.scalar(select(Player).where(Player.normalized_name == "virat kohli"))
    assert kohli.date_of_birth is None and kohli.country is None and kohli.primary_role is None
    assert kohli.is_overseas is False  # stated by the official squad list
    assert kohli.verification_status == "unverified"


def test_conflicts_are_recorded_not_silently_resolved(db, imported_dataset):
    conflicts = db.scalars(select(SourceConflict).where(SourceConflict.season_year == 2026)).all()
    assert len(conflicts) == 38
    by_key = {(c.entity_key, c.field): c for c in conflicts}
    overseas = by_key[("2026:main", "overseas_players_sold")]
    assert overseas.chosen_value == "29" and overseas.status == "resolved"
    assert any("28" in o for o in overseas.observed) and any("29" in o for o in overseas.observed)
    assert by_key[("2026:main", "player_count")].chosen_value == "369"
    open_items = {(c.entity_key, c.field) for c in conflicts if c.status == "open"}
    assert open_items == {
        ("2026:RCB", "post_auction_overseas_count"),
        ("2026:SRH", "post_auction_overseas_count"),
    }
    assert all(c.resolution_note for c in conflicts)


# Identity --------------------------------------------------------------------------------


def test_player_identity_is_not_name_alone(db, imported_dataset):
    # Every source row maps to exactly one player through a stable source key.
    assert (
        db.scalar(
            select(func.count())
            .select_from(PlayerSourceKey)
            .where(PlayerSourceKey.source_code.not_like("ipl2025%"))
        )
        == 369 + 173 + 71
    )
    methods = Counter(db.scalars(select(PlayerSourceKey.match_method)))
    assert set(methods) <= {"created", "ipl_profile_uuid", "name_dob", "name_exact_unique"}
    # Released players who re-entered the auction were linked, not duplicated.
    conway = db.scalars(select(Player).where(Player.normalized_name == "devon conway")).all()
    assert len(conway) == 1


def test_possible_duplicates_are_flagged_not_merged(db, imported_dataset):
    flags = db.execute(
        select(PlayerIdentityFlag, Player.full_name).join(
            Player, Player.id == PlayerIdentityFlag.player_id
        )
    ).all()
    names = {n for _, n in flags}
    assert {"Chetan Sarkariya", "Chetan Sakariya"} & names
    for flag, _ in flags:
        assert flag.status == "open"
        assert db.get(Player, flag.player_id) is not None
        assert db.get(Player, flag.candidate_player_id) is not None


# Pipeline behaviour -------------------------------------------------------------------------


def test_committed_csvs_validate():
    report = load_and_validate(DATA_DIR)
    assert report.ok, report.errors
    statuses = Counter(c.status for c in report.checks)
    assert statuses["fail"] == 0
    assert statuses["documented_conflict"] == 10


def test_import_is_idempotent(db, imported_dataset):
    before = counts(db)
    report = run_import(db, DATA_DIR)
    assert report.status == "succeeded"
    assert counts(db) == before
    assert all(s.created == 0 for s in report.stats.values())
    assert report.differences == []


def test_dry_run_writes_nothing(db, imported_dataset, tmp_path):
    data = copy_dataset(tmp_path)
    rewrite(
        data / "franchises.csv",
        lambda rows: [{**r, "notes": r["notes"] + " (edited)"} for r in rows],
    )
    before = counts(db)
    report = run_import(db, data, dry_run=True)
    assert report.status == "dry_run"
    assert counts(db) == before
    assert db.scalar(select(func.count()).where(ImportRun.status == "dry_run")) >= 1


def test_invalid_csv_is_rejected_before_any_write(db, imported_dataset, tmp_path):
    data = copy_dataset(tmp_path)
    rewrite(
        data / "auction_results_2026.csv",
        lambda rows: [{**rows[0], "final_price_inr_crore": "25.2000000001"}, *rows[1:]],
    )
    before = counts(db)
    report = run_import(db, data)
    assert report.status == "failed"
    assert any("not a valid number" in e for e in report.validation["errors"])
    assert counts(db) == before


@pytest.mark.parametrize(
    ("file", "mutate", "expected"),
    [
        ("franchises.csv", lambda rows: rows[:-1], "franchise_count"),
        ("retained_players_2026.csv", lambda rows: rows[1:], "CSK.retained_rows_match_count"),
        (
            "released_players_2026.csv",
            lambda rows: [
                *rows,
                {**rows[0], "franchise_code": "CSK", "player_name": "Ruturaj Gaikwad"},
            ],
            "retained_and_released_disjoint_per_franchise",
        ),
        (
            "franchise_seasons_2026.csv",
            lambda rows: [{**rows[0], "remaining_purse_inr_crore": "43.5"}, *rows[1:]],
            "CSK.spend_plus_remaining_equals_total_purse",
        ),
        ("auction_results_2026.csv", lambda rows: rows[1:], "players_sold"),
    ],
)
def test_reconciliation_catches_contradictions(tmp_path, file, mutate, expected):
    data = copy_dataset(tmp_path)
    rewrite(data / file, mutate)
    report = load_and_validate(data)
    assert not report.ok
    assert expected in {c.name for c in report.checks if c.status == "fail"}


def test_missing_provenance_is_rejected(tmp_path):
    data = copy_dataset(tmp_path)
    rewrite(
        data / "auction_list_2026.csv", lambda rows: [{**rows[0], "source_code": ""}, *rows[1:]]
    )
    report = load_and_validate(data)
    assert any("source_code" in e for e in report.errors)
    data2 = copy_dataset(tmp_path / "b")
    rewrite(
        data2 / "auction_list_2026.csv",
        lambda rows: [{**rows[0], "verification_status": "probably"}, *rows[1:]],
    )
    assert any("verification_status" in e for e in load_and_validate(data2).errors)


def test_failed_import_rolls_back_everything(db, imported_dataset, tmp_path, monkeypatch):
    data = copy_dataset(tmp_path)
    # A different manifest means a new dataset version would be written before the failure.
    rewrite(
        data / "franchises.csv", lambda rows: [{**r, "notes": r["notes"] + " v2"} for r in rows]
    )
    before = counts(db)

    def boom(self):
        raise RuntimeError("simulated failure after partial writes")

    monkeypatch.setattr(ipl_2026._Importer, "import_releases", boom)
    report = run_import(db, data)
    assert report.status == "failed"
    assert "simulated failure" in report.errors[0]
    assert counts(db) == before
    assert db.scalar(select(func.count()).where(ImportRun.status == "failed")) >= 1


def test_import_never_overwrites_existing_values(db, imported_dataset, tmp_path):
    data = copy_dataset(tmp_path)
    rewrite(
        data / "franchises.csv",
        lambda rows: [{**rows[0], "franchise_name": "Renamed Franchise"}, *rows[1:]],
    )
    report = run_import(db, data, dry_run=True)
    assert report.status == "dry_run"
    assert any(
        d["field"] == "name" and d["incoming"] == "Renamed Franchise" for d in report.differences
    )
    assert db.scalar(select(Franchise.name).where(Franchise.code == "CSK")) == "Chennai Super Kings"


def test_phase1_tables_untouched_by_import(imported_dataset):
    with get_engine().connect() as conn:
        cols = set(
            conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns WHERE table_name = 'users'"
                )
            ).scalars()
        )
    assert {"id", "email", "password_hash", "role"} <= cols
