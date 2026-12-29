"""Transactional, idempotent import of the validated IPL 2026 dataset.

Rules:
- The whole import is one database transaction. Any error rolls everything back.
- Dry runs execute every step and then roll back.
- Natural keys make every write an upsert, so re-running creates nothing new.
- Existing values are never overwritten or deleted. A null is filled; a differing value is
  kept as-is and reported for human review.
- Players are matched by source key, then official IPL profile id, then name plus date of
  birth, then a unique exact name with a consistent overseas flag. Anything weaker creates
  a new player plus a review flag. Nothing is merged automatically.
"""

import logging
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime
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
    PlayerIdentityFlag,
    PlayerRelease,
    PlayerSourceKey,
    Season,
)
from app.data_import.normalizers.money import crore_to_paise, lakh_to_paise
from app.data_import.normalizers.names import is_possible_same_person, normalize_name
from app.data_import.reports.report import ImportReport
from app.data_import.seasons import PROFILES
from app.data_import.validators.dataset import Dataset, load_dataset
from app.provenance.models import (
    DatasetVersion,
    DataSource,
    ImportRun,
    PublishedFigure,
    SourceConflict,
)

logger = logging.getLogger(__name__)

PROFILE = PROFILES[2026]
DATASET_CODE = PROFILE.dataset_code
SEASON = PROFILE.season
RETENTION_DATE = PROFILE.retention_date
AUCTION_DATE = PROFILE.auction_date
EVENT_CODE = PROFILE.event_code


def _b(value: str) -> bool | None:
    return None if value == "" else value == "true"


def _i(value: str) -> int | None:
    return None if value == "" else int(value)


def _crore(value: str) -> int | None:
    return None if value == "" else crore_to_paise(value)


def _lakh(value: str) -> int | None:
    return None if value == "" else lakh_to_paise(value)


def _s(value: str) -> str | None:
    return value or None


class _Importer:
    def __init__(self, db: Session, dataset: Dataset, report: ImportReport) -> None:
        self.db = db
        self.t = dataset.tables
        self.report = report
        self.sources: dict[str, DataSource] = {}
        self.franchises: dict[str, Franchise] = {}
        self.version: DatasetVersion | None = None

    # Generic upsert --------------------------------------------------------------------
    def upsert(self, model, key: dict, values: dict, label: str):
        stats = self.report.stats[label]
        obj = self.db.scalar(select(model).filter_by(**key))
        if obj is None:
            obj = model(**key, **values)
            self.db.add(obj)
            self.db.flush()
            stats.created += 1
            return obj
        changed = False
        for name, value in values.items():
            current = getattr(obj, name)
            if value is None or current == value:
                continue
            if current is None:
                setattr(obj, name, value)
                changed = True
            else:
                self.report.differences.append(
                    {
                        "entity": label,
                        "key": {k: str(v) for k, v in key.items()},
                        "field": name,
                        "existing": str(current),
                        "incoming": str(value),
                    }
                )
                stats.differing_kept += 1
        if changed:
            stats.filled += 1
        else:
            stats.unchanged += 1
        return obj

    # Steps ----------------------------------------------------------------------------
    def run(self) -> None:
        self.import_sources()
        self.import_version()
        self.upsert(
            Season, {"year": SEASON}, {"competition": "IPL", "name": "TATA IPL 2026"}, "seasons"
        )
        self.import_franchises()
        self.import_franchise_seasons()
        self.import_figures()
        event = self.import_event()
        self.players = PlayerResolver(self)
        list_players = self.import_auction_list_players()
        self.import_auction_records(event, list_players)
        self.import_releases()
        self.import_retained()
        self.import_conflicts()
        self.players.write_flags()

    def import_sources(self) -> None:
        for r in self.t["data_sources"]:
            self.sources[r["source_code"]] = self.upsert(
                DataSource,
                {"code": r["source_code"]},
                {
                    "title": r["title"],
                    "publisher": r["publisher"],
                    "url": r["url"],
                    "source_kind": r["source_kind"],
                    "content_type": r["content_type"],
                    "published_on": date.fromisoformat(r["published_on"])
                    if r["published_on"]
                    else None,
                    "retrieved_at": datetime.fromisoformat(
                        r["retrieved_at_utc"].replace("Z", "+00:00")
                    ),
                    "sha256": _s(r["sha256"]),
                    "terms_note": _s(r["terms_note"]),
                },
                "data_sources",
            )

    def import_version(self) -> None:
        self.version = self.upsert(
            DatasetVersion,
            {"manifest_sha256": self.report.manifest_sha256},
            {
                "code": DATASET_CODE,
                "season_year": SEASON,
                "status": "imported",
                "file_manifest": self.report.validation.get("_manifest", {}),
            },
            "dataset_versions",
        )

    def src(self, code: str) -> uuid.UUID:
        return self.sources[code].id

    def import_franchises(self) -> None:
        for r in self.t["franchises"]:
            self.franchises[r["franchise_code"]] = self.upsert(
                Franchise,
                {"code": r["franchise_code"]},
                {
                    "name": r["franchise_name"],
                    "city": _s(r["city"]),
                    "ipl_profile_url": _s(r["ipl_profile_url"]),
                    "official_website": _s(r["official_website"]),
                    "logo_asset_ref": _s(r["logo_asset_ref"]),
                    "logo_license_note": _s(r["logo_license_note"]),
                    "is_active": _b(r["is_active"]),
                    "source_id": self.src(r["source_code"]),
                    "verification_status": r["verification_status"],
                },
                "franchises",
            )

    def import_franchise_seasons(self) -> None:
        for r in self.t["franchise_seasons_2026"]:
            self.upsert(
                FranchiseSeason,
                {
                    "franchise_id": self.franchises[r["franchise_code"]].id,
                    "season_year": int(r["season"]),
                },
                {
                    "retained_player_count": int(r["retained_player_count"]),
                    "retained_overseas_count": int(r["retained_overseas_count"]),
                    "retained_spend_paise": _crore(r["retained_spend_inr_crore"]),
                    "remaining_purse_paise": _crore(r["remaining_purse_inr_crore"]),
                    "total_purse_paise": _crore(r["total_purse_inr_crore"]),
                    "available_slots": _i(r["available_slots"]),
                    "available_overseas_slots": _i(r["available_overseas_slots"]),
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
        for r in self.t["published_figures_2026"]:
            self.upsert(
                PublishedFigure,
                {
                    "season_year": int(r["season"]),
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
            {"code": EVENT_CODE},
            {
                "season_year": SEASON,
                "auction_type": "MINI",
                "held_on": AUCTION_DATE,
                "venue": "Etihad Arena, Abu Dhabi",
                "source_id": self.src("ipl2026_retentions_article"),
                "dataset_version_id": self.version.id,
            },
            "historical_auction_events",
        )

    def import_auction_list_players(self) -> dict[int, Player]:
        results = {int(r["matched_list_sr_no"]): r for r in self.t["auction_results_2026"]}
        players: dict[int, Player] = {}
        for r in self.t["auction_list_2026"]:
            sr = int(r["list_sr_no"])
            sold = results.get(sr)
            profile = (
                uuid.UUID(sold["ipl_profile_uuid"]) if sold and sold["ipl_profile_uuid"] else None
            )
            players[sr] = self.players.resolve(
                source_code="ipl2026_auction_list_pdf",
                record_key=f"sr:{sr}",
                name=r["full_name"],
                attrs={
                    "first_name": _s(r["first_name"]),
                    "surname": _s(r["surname"]),
                    "country": r["country"],
                    "is_overseas": _b(r["is_overseas"]),
                    "date_of_birth": date.fromisoformat(r["date_of_birth"]),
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
        results = {int(r["matched_list_sr_no"]): r for r in self.t["auction_results_2026"]}
        for r in self.t["auction_list_2026"]:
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
                    "outcome_source_id": self.src("ipl2026_auction_sold_page"),
                    "outcome_basis": "official_sold_record" if sold else "absent_from_sold_records",
                    "dataset_version_id": self.version.id,
                    # Unsold is inferred from absence in the official sold records.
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
                        "effective_from": AUCTION_DATE,
                        "source_id": self.src(sold["source_code"]),
                        "dataset_version_id": self.version.id,
                        "verification_status": "verified",
                    },
                    "franchise_season_rosters",
                )

    def import_releases(self) -> None:
        for r in self.t["released_players_2026"]:
            player = self.players.resolve(
                source_code=r["source_code"],
                record_key=f"{r['franchise_code']}:{normalize_name(r['player_name'])}",
                name=r["player_name"],
                attrs={"is_overseas": _b(r["is_overseas"]), "verification_status": "unverified"},
            )
            self.upsert(
                PlayerRelease,
                {
                    "franchise_id": self.franchises[r["franchise_code"]].id,
                    "player_id": player.id,
                    "season_year": int(r["season"]),
                },
                {
                    "previous_contract_paise": _lakh(r["previous_contract_inr_lakh"]),
                    "is_overseas": _b(r["is_overseas"]),
                    "released_on": RETENTION_DATE,
                    "source_id": self.src(r["source_code"]),
                    "dataset_version_id": self.version.id,
                    "verification_status": r["verification_status"],
                },
                "player_releases",
            )

    def import_retained(self) -> None:
        for r in self.t["retained_players_2026"]:
            player = self.players.resolve(
                source_code=r["source_code"],
                record_key=f"{r['franchise_code']}:{normalize_name(r['player_name'])}",
                name=r["player_name"],
                attrs={"is_overseas": _b(r["is_overseas"]), "verification_status": "unverified"},
            )
            self.upsert(
                FranchiseSeasonRoster,
                {
                    "franchise_id": self.franchises[r["franchise_code"]].id,
                    "player_id": player.id,
                    "season_year": int(r["season"]),
                    "acquisition_type": "TRADE" if r["is_traded_in"] == "true" else "RETAINED",
                },
                {
                    "contract_amount_paise": _lakh(r["retention_amount_inr_lakh"]),
                    "is_overseas": _b(r["is_overseas"]),
                    "effective_from": RETENTION_DATE,
                    "source_id": self.src(r["source_code"]),
                    "dataset_version_id": self.version.id,
                    "verification_status": r["verification_status"],
                },
                "franchise_season_rosters",
            )

    def import_conflicts(self) -> None:
        for r in self.t["source_conflicts_2026"]:
            self.upsert(
                SourceConflict,
                {
                    "season_year": int(r["season"]),
                    "entity_type": r["entity_type"],
                    "entity_key": r["entity_key"],
                    "field": r["field"],
                },
                {
                    "observed": [part for part in r["observed"].split(" || ")],
                    "status": r["status"],
                    "chosen_value": _s(r["chosen_value"]),
                    "resolution_note": r["resolution_note"],
                    "dataset_version_id": self.version.id,
                },
                "source_conflicts",
            )


class PlayerResolver:
    """Deterministic identity resolution. Weak evidence produces review flags, not merges."""

    def __init__(self, importer: _Importer) -> None:
        self.imp = importer
        self.db = importer.db
        self.by_name: dict[str, list[Player]] = defaultdict(list)
        for p in self.db.scalars(select(Player)):
            self.by_name[p.normalized_name].append(p)
        self.new_players: list[Player] = []
        self.pending_flags: dict[tuple[uuid.UUID, uuid.UUID], tuple[str, float]] = {}

    def resolve(self, source_code: str, record_key: str, name: str, attrs: dict) -> Player:
        stats = self.imp.report.stats["players"]
        norm = normalize_name(name)
        key = self.db.scalar(
            select(PlayerSourceKey).filter_by(source_code=source_code, record_key=record_key)
        )
        if key is not None:
            player = self.db.get(Player, key.player_id)
            self._fill(player, attrs)
            return player

        player, method = None, "created"
        profile = attrs.get("ipl_profile_uuid")
        if profile is not None:
            player = self.db.scalar(select(Player).filter_by(ipl_profile_uuid=profile))
            method = "ipl_profile_uuid" if player else method
        if player is None and attrs.get("date_of_birth") is not None:
            player = next(
                (p for p in self.by_name[norm] if p.date_of_birth == attrs["date_of_birth"]), None
            )
            method = "name_dob" if player else method
        if player is None:
            overseas = attrs.get("is_overseas")
            candidates = [
                p
                for p in self.by_name[norm]
                if overseas is None or p.is_overseas is None or p.is_overseas == overseas
            ]
            dob = attrs.get("date_of_birth")
            if dob is not None:
                candidates = [p for p in candidates if p.date_of_birth is None]
            if len(candidates) == 1:
                player, method = candidates[0], "name_exact_unique"
            elif len(candidates) > 1:
                for c in candidates:
                    self._queue_flag(None, c, "AMBIGUOUS_EXACT_NAME", 1.0)

        if player is None:
            player = Player(full_name=name, normalized_name=norm, **attrs)
            self.db.add(player)
            self.db.flush()
            stats.created += 1
            self.by_name[norm].append(player)
            self.new_players.append(player)
        else:
            self._fill(player, attrs)

        self.db.add(
            PlayerSourceKey(
                player_id=player.id,
                source_code=source_code,
                record_key=record_key,
                source_name=name,
                match_method=method,
            )
        )
        self.imp.report.stats["player_source_keys"].created += 1
        self.db.flush()
        return player

    def _fill(self, player: Player, attrs: dict) -> None:
        stats = self.imp.report.stats["players"]
        changed = False
        for field_name, value in attrs.items():
            if field_name == "verification_status":
                if value == "verified" and player.verification_status != "verified":
                    player.verification_status = "verified"
                    changed = True
                continue
            current = getattr(player, field_name)
            if value is None or current == value:
                continue
            if current is None:
                setattr(player, field_name, value)
                changed = True
            else:
                self.imp.report.differences.append(
                    {
                        "entity": "players",
                        "key": {"player_id": str(player.id)},
                        "field": field_name,
                        "existing": str(current),
                        "incoming": str(value),
                    }
                )
                stats.differing_kept += 1
        if changed:
            player.updated_at = datetime.now(UTC)
            stats.filled += 1
        else:
            stats.unchanged += 1

    def _queue_flag(self, a: Player | None, b: Player, reason: str, score: float) -> None:
        if a is None or a.id == b.id:
            return
        pair = tuple(sorted((a.id, b.id), key=str))
        self.pending_flags.setdefault(pair, (reason, score))

    def write_flags(self) -> None:
        """Compare each newly created player with similar existing ones (blocked by name token)."""
        all_players = [p for group in self.by_name.values() for p in group]
        by_token: dict[str, list[Player]] = defaultdict(list)
        for p in all_players:
            tokens = p.normalized_name.split()
            for t in {tokens[0], tokens[-1]} if tokens else set():
                by_token[t].append(p)
        for new in self.new_players:
            tokens = new.normalized_name.split()
            seen = set()
            for t in {tokens[0], tokens[-1]} if tokens else set():
                for other in by_token[t]:
                    if other.id == new.id or other.id in seen:
                        continue
                    seen.add(other.id)
                    if (
                        new.date_of_birth
                        and other.date_of_birth
                        and new.date_of_birth != other.date_of_birth
                    ):
                        continue
                    if (
                        new.is_overseas is not None
                        and other.is_overseas is not None
                        and new.is_overseas != other.is_overseas
                    ):
                        continue
                    same, score, reason = is_possible_same_person(new.full_name, other.full_name)
                    if same:
                        self._queue_flag(new, other, reason, score)
        stats = self.imp.report.stats["player_identity_flags"]
        for (a_id, b_id), (reason, score) in sorted(
            self.pending_flags.items(), key=lambda kv: str(kv[0])
        ):
            exists = self.db.scalar(
                select(PlayerIdentityFlag).filter_by(player_id=a_id, candidate_player_id=b_id)
            )
            if exists:
                stats.unchanged += 1
                continue
            self.db.add(
                PlayerIdentityFlag(
                    player_id=a_id, candidate_player_id=b_id, reason=reason, similarity=score
                )
            )
            stats.created += 1
            a, b = self.db.get(Player, a_id), self.db.get(Player, b_id)
            self.imp.report.identity_flags.append(
                {
                    "player": a.full_name,
                    "candidate": b.full_name,
                    "reason": reason,
                    "similarity": score,
                }
            )
        self.db.flush()


def run_import(db: Session, data_dir: Path, dry_run: bool = False) -> ImportReport:
    started = datetime.now(UTC)
    dataset = load_dataset(data_dir)
    validation = dataset.report
    report = ImportReport(DATASET_CODE, validation.manifest_sha256, dry_run)
    report.validation = validation.as_dict()
    report.validation["_manifest"] = validation.manifest
    if not validation.ok:
        report.status = "failed"
        report.errors.append("Validation failed; nothing was written.")
        _log_run(db, report, started)
        return report
    try:
        _Importer(db, dataset, report).run()
        if dry_run:
            db.rollback()
            report.status = "dry_run"
            _log_run(db, report, started)
            return report
        db.flush()
        report.status = "succeeded"
        _log_run(db, report, started, commit=False)
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.exception("Import failed")
        report.status = "failed"
        report.errors.append(f"{type(exc).__name__}: {exc}")
        _log_run(db, report, started)
    return report


def _log_run(
    db: Session,
    report: ImportReport,
    started: datetime,
    commit: bool = True,
    season: int = SEASON,
    importer_version: str = PROFILE.importer_version,
) -> None:
    summary = report.as_dict()
    summary.pop("validation", None)
    summary["season_year"] = season
    summary["importer_version"] = importer_version
    db.add(
        ImportRun(
            dataset_code=report.dataset_code,
            manifest_sha256=report.manifest_sha256 or "0" * 64,
            dry_run=report.dry_run,
            status=report.status,
            started_at=started,
            finished_at=datetime.now(UTC),
            summary=summary,
            errors=report.errors,
        )
    )
    if commit:
        db.commit()
