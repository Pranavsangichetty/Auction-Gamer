"""Transactional, idempotent import of the validated IPL 2025 dataset.

Reuses the 2026 importer's generic upsert, provenance and player resolver, so the same rules
apply: one transaction, dry runs roll back, existing values are never overwritten and weak
identity evidence creates review flags instead of merges. Players are linked across seasons by
their official IPL profile id, then name plus date of birth.

No retained-player rows are written: the reviewed official sources do not name them. The
season's franchise records still carry the official-derived retained counts and spend, so the
gap is explicit and the engine refuses to lock a 2025 auction instead of inventing squads.
"""

import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalog.models import (
    Franchise,
    FranchiseSeason,
    FranchiseSeasonRoster,
    HistoricalAuctionEvent,
    Player,
    PlayerAuctionRecord,
    Season,
)
from app.data_import.importers.ipl_2026 import _b, _crore, _i, _Importer, _log_run, _s
from app.data_import.normalizers.money import crore_to_paise, lakh_to_paise
from app.data_import.reports.report import ImportReport
from app.data_import.seasons import PROFILES
from app.data_import.validators.dataset_2025 import load_dataset
from app.provenance.models import DatasetVersion, PublishedFigure, SourceConflict

logger = logging.getLogger(__name__)

PROFILE = PROFILES[2025]
SEASON = PROFILE.season


class _Importer2025(_Importer):
    def run(self) -> None:
        self.import_sources()
        self.import_version()
        self.upsert(
            Season, {"year": SEASON}, {"competition": "IPL", "name": "TATA IPL 2025"}, "seasons"
        )
        self.import_franchises()
        self.import_franchise_seasons()
        self.import_figures()
        event = self.import_event()
        from app.data_import.importers.ipl_2026 import PlayerResolver

        self.players = PlayerResolver(self)
        players = self.import_auction_list_players()
        self.import_auction_records(event, players)
        self.import_conflicts()
        self.players.write_flags()
        self.mark_registry()

    def import_franchises(self) -> None:
        """Franchise identity is shared across seasons: reuse rows, create only missing ones.

        Comparing 2025 provenance against an identity row first written from 2026 sources
        would only report noise; season facts live in franchise_seasons, not on the identity.
        """
        existing = {f.code: f for f in self.db.scalars(select(Franchise))}
        missing = [r for r in self.t["franchises"] if r["franchise_code"] not in existing]
        self.franchises = dict(existing)
        if missing:
            rows, self.t["franchises"] = self.t["franchises"], missing
            try:
                super().import_franchises()
            finally:
                self.t["franchises"] = rows
        self.report.stats["franchises"].unchanged += len(self.t["franchises"]) - len(missing)

    def import_version(self) -> None:
        self.version = self.upsert(
            DatasetVersion,
            {"manifest_sha256": self.report.manifest_sha256},
            {
                "code": PROFILE.dataset_code,
                "season_year": SEASON,
                "status": "imported",
                "file_manifest": self.report.validation.get("_manifest", {}),
            },
            "dataset_versions",
        )

    def import_franchise_seasons(self) -> None:
        for r in self.t["franchise_seasons_2025"]:
            self.upsert(
                FranchiseSeason,
                {"franchise_id": self.franchises[r["franchise_code"]].id, "season_year": SEASON},
                {
                    "retained_player_count": int(r["retained_player_count"]),
                    "retained_overseas_count": int(r["retained_overseas_count"]),
                    "retained_spend_paise": _crore(r["retained_spend_inr_crore"]),
                    "remaining_purse_paise": _crore(r["remaining_purse_inr_crore"]),
                    "total_purse_paise": _crore(r["total_purse_inr_crore"]),
                    "available_slots": None,
                    "available_overseas_slots": None,
                    "post_auction_purse_paise": _crore(r["post_auction_purse_inr_crore"]),
                    "post_auction_squad_size": _i(r["post_auction_squad_size"]),
                    "post_auction_overseas_count": _i(r["post_auction_overseas_count"]),
                    "source_id": self.src(r["source_code"]),
                    "post_auction_source_id": self.src(r["post_auction_source_code"])
                    if r["post_auction_source_code"]
                    else None,
                    "dataset_version_id": self.version.id,
                    "verification_status": r["verification_status"],
                    "notes": _s(r["notes"]),
                },
                "franchise_seasons",
            )

    def import_figures(self) -> None:
        for r in self.t["published_figures_2025"]:
            self.upsert(
                PublishedFigure,
                {
                    "season_year": SEASON,
                    "scope": r["scope"],
                    "metric": r["metric"],
                    "source_id": self.src(r["source_code"]),
                },
                {"value": int(r["value"]), "unit": r["unit"], "source_text": _s(r["source_text"])},
                "published_figures",
            )

    def import_event(self) -> HistoricalAuctionEvent:
        return self.upsert(
            HistoricalAuctionEvent,
            {"code": PROFILE.event_code},
            {
                "season_year": SEASON,
                "auction_type": PROFILE.auction_type,
                "held_on": PROFILE.auction_date,
                "venue": "Jeddah, Saudi Arabia",
                "source_id": self.src("ipl2025_auction_overview_page"),
                "dataset_version_id": self.version.id,
            },
            "historical_auction_events",
        )

    def import_auction_list_players(self) -> dict[int, Player]:
        results = {int(r["matched_list_sr_no"]): r for r in self.t["auction_results_2025"]}
        players: dict[int, Player] = {}
        for r in self.t["auction_list_2025"]:
            sr = int(r["list_sr_no"])
            sold = results.get(sr)
            profile = (
                uuid.UUID(sold["ipl_profile_uuid"]) if sold and sold["ipl_profile_uuid"] else None
            )
            players[sr] = self.players.resolve(
                source_code="ipl2025_auction_list_pdf",
                record_key=f"sr:{sr}",
                name=r["full_name"],
                attrs={
                    "country": r["country"],
                    "is_overseas": _b(r["is_overseas"]),
                    "date_of_birth": datetime.fromisoformat(r["date_of_birth"]).date(),
                    "batting_style": _s(r["batting_style"]),
                    "bowling_style": _s(r["bowling_style"]),
                    "primary_role": r["primary_role"],
                    "is_wicketkeeper": _b(r["is_wicketkeeper"]),
                    "state_association": _s(r["state_association"]),
                    "ipl_profile_uuid": profile,
                    "verification_status": "verified",
                },
            )
        return players

    def import_auction_records(self, event, players: dict[int, Player]) -> None:
        results = {int(r["matched_list_sr_no"]): r for r in self.t["auction_results_2025"]}
        for r in self.t["auction_list_2025"]:
            sr = int(r["list_sr_no"])
            sold = results.get(sr)
            record = self.upsert(
                PlayerAuctionRecord,
                {"event_id": event.id, "player_id": players[sr].id},
                {
                    "list_sr_no": sr,
                    "set_no": _i(r["set_no"]),
                    "set_code": _s(r["set_code"]),
                    "reserve_price_paise": lakh_to_paise(r["reserve_price_inr_lakh"]),
                    "capped_status": r["capped_status"],
                    "previous_team_code": _s(r["previous_team_code"]),
                    "outcome": "SOLD" if sold else "UNSOLD",
                    "buyer_franchise_id": self.franchises[sold["franchise_code"]].id
                    if sold
                    else None,
                    "final_price_paise": crore_to_paise(sold["final_price_inr_crore"])
                    if sold
                    else None,
                    "registration_source_id": self.src(r["source_code"]),
                    "outcome_source_id": self.src("ipl2025_auction_overview_page"),
                    "outcome_basis": "official_sold_record" if sold else "absent_from_sold_records",
                    "dataset_version_id": self.version.id,
                    "verification_status": "verified" if sold else "unverified",
                },
                "player_auction_records",
            )
            if sold:
                self.upsert(
                    FranchiseSeasonRoster,
                    {
                        "franchise_id": self.franchises[sold["franchise_code"]].id,
                        "player_id": players[sr].id,
                        "season_year": SEASON,
                        "acquisition_type": "AUCTION",
                    },
                    {
                        "player_auction_record_id": record.id,
                        "contract_amount_paise": crore_to_paise(sold["final_price_inr_crore"]),
                        "is_overseas": _b(sold["is_overseas"]),
                        "effective_from": PROFILE.auction_date,
                        "source_id": self.src(sold["source_code"]),
                        "dataset_version_id": self.version.id,
                        "verification_status": "verified",
                    },
                    "franchise_season_rosters",
                )

    def import_conflicts(self) -> None:
        for r in self.t["source_conflicts_2025"]:
            self.upsert(
                SourceConflict,
                {
                    "season_year": SEASON,
                    "entity_type": r["entity_type"],
                    "entity_key": r["entity_key"],
                    "field": r["field"],
                },
                {
                    "observed": r["observed"].split(" || "),
                    "status": r["status"],
                    "chosen_value": _s(r["chosen_value"]),
                    "resolution_note": r["resolution_note"],
                    "dataset_version_id": self.version.id,
                },
                "source_conflicts",
            )

    def mark_registry(self) -> None:
        """Record that 2025 data now exists. Registry status, not a historical fact."""
        season = self.db.get(Season, SEASON)
        if season.data_status in ("NOT_IMPORTED", "NOT_YET_AVAILABLE"):
            season.data_status = "PARTIALLY_VERIFIED"
            season.status = "CONFIGURED"
            season.notes = (
                "Imported in Phase 3.2 from official sources: auction list, sold records, team "
                "totals and the 2025-27 regulations. Retained player names are not published in "
                "those sources, so carry-over squads cannot be built."
            )
            season.updated_at = datetime.now(UTC)


def run_import(db: Session, data_dir: Path, dry_run: bool = False) -> ImportReport:
    started = datetime.now(UTC)
    dataset = load_dataset(data_dir)
    validation = dataset.report
    report = ImportReport(PROFILE.dataset_code, validation.manifest_sha256, dry_run)
    report.validation = validation.as_dict()
    report.validation["_manifest"] = validation.manifest
    if not validation.ok:
        report.status = "failed"
        report.errors.append("Validation failed; nothing was written.")
        _log_run(db, report, started, season=SEASON, importer_version=PROFILE.importer_version)
        return report
    try:
        _Importer2025(db, dataset, report).run()
        if dry_run:
            db.rollback()
            report.status = "dry_run"
            _log_run(db, report, started, season=SEASON, importer_version=PROFILE.importer_version)
            return report
        db.flush()
        report.status = "succeeded"
        _log_run(
            db,
            report,
            started,
            commit=False,
            season=SEASON,
            importer_version=PROFILE.importer_version,
        )
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.exception("Import failed")
        report.status = "failed"
        report.errors.append(f"{type(exc).__name__}: {exc}")
        _log_run(db, report, started, season=SEASON, importer_version=PROFILE.importer_version)
    return report
