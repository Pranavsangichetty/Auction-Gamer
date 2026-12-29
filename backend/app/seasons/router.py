"""Season registry endpoints. Read-only; every route requires an authenticated user."""

from fastapi import APIRouter, Path
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auctions.models import AuctionRuleset
from app.auctions.rules import (
    PRESET_SEASONS,
    SIMULATION_PRESETS,
    historically_eligible,
    ruleset_verification,
    rulesets_for_season,
)
from app.auth.dependencies import CurrentPrincipal, DbSession
from app.catalog.models import Season
from app.core.errors import AppError
from app.seasons import eligibility

router = APIRouter(tags=["seasons"])

Year = Path(ge=2008, le=2100)


def _season_or_404(db: Session, year: int) -> Season:
    season = db.get(Season, year)
    if season is None:
        raise AppError("NOT_FOUND", "Season not found", 404)
    return season


def registry_entry(db: Session, season: Season) -> dict:
    result = eligibility.evaluate(db, season)
    return {
        "year": season.year,
        "competition": season.competition,
        "name": season.name,
        "status": season.status,
        "auction_format": season.auction_format,
        "format_verification": season.format_verification,
        "format_source_url": season.format_source_url,
        "data_status": season.data_status,
        "notes": season.notes,
        "historical_eligible": not result.historical,
        "simulation_eligible": not result.simulation,
        "availability": availability(result),
    }


def availability(result: eligibility.Eligibility) -> str:
    """One label for the UI. Never claims more than the blockers allow."""
    if not result.historical:
        return "HISTORICALLY_VERIFIED"
    if not result.simulation:
        return "SIMULATION_ONLY"
    if result.data.auction_list_count or result.data.franchise_season_count:
        return "PARTIALLY_CONFIGURED"
    return "NOT_YET_CONFIGURED"


@router.get("/seasons/{year}")
def season_detail(_: CurrentPrincipal, db: DbSession, year: int = Year):
    season = _season_or_404(db, year)
    result = eligibility.evaluate(db, season)
    return registry_entry(db, season) | {"eligibility": result.as_json()}


@router.get("/seasons/{year}/rules")
def season_rules(_: CurrentPrincipal, db: DbSession, year: int = Year):
    _season_or_404(db, year)
    stored = {
        (r.code, r.version): r
        for r in db.scalars(select(AuctionRuleset).where(AuctionRuleset.season_year == year))
    }
    versions = []
    for r in rulesets_for_season(year):
        row = stored.get((r.code, r.version))
        versions.append(
            r.as_json()
            | {
                "sha256": r.sha256(),
                "verification_status": ruleset_verification(r),
                "historical_eligible": historically_eligible(r),
                "persisted": row is not None,
                "persisted_sha_matches": row is None or row.sha256 == r.sha256(),
            }
        )
    presets = {
        name: {"values": values, "status": "SIMULATION_ASSUMPTION", "owner_approved": False}
        for name, values in SIMULATION_PRESETS.items()
        if year in PRESET_SEASONS[name]
    }
    return {
        "season_year": year,
        "current": versions[-1]["version"] if versions else None,
        "versions": versions,
        "simulation_presets": presets,
    }


@router.get("/seasons/{year}/eligibility")
def season_eligibility(_: CurrentPrincipal, db: DbSession, year: int = Year):
    return eligibility.evaluate(db, _season_or_404(db, year)).as_json()
