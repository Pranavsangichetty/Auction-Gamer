"""Whether a season can host a historical or a simulation auction, and why not.

A registry row alone never makes a season playable. Historical mode needs a verified format,
source-backed season data and every essential rule officially confirmed. Simulation mode needs
the season's real player pool and franchise records; it may fill unconfirmed rules with
labelled assumptions but never invents players, purses or outcomes.
"""

from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auctions.rules import (
    PRESET_SEASONS,
    SIMULATION_ASSUMPTIONS_V1,
    VERIFIED_STATUSES,
    Ruleset,
    rulesets_for_season,
)
from app.catalog.models import (
    FranchiseSeason,
    FranchiseSeasonRoster,
    HistoricalAuctionEvent,
    PlayerAuctionRecord,
    Season,
)

SOURCE_BACKED_DATA = ("VERIFIED", "PARTIALLY_VERIFIED")


@dataclass
class Blocker:
    code: str
    detail: str


@dataclass
class SeasonData:
    event_code: str | None
    auction_list_count: int
    franchise_season_count: int
    franchises_without_purse: int
    retained_expected: int = 0
    retained_named: int = 0


@dataclass
class Eligibility:
    year: int
    ruleset: Ruleset | None
    data: SeasonData
    historical: list[Blocker] = field(default_factory=list)
    simulation: list[Blocker] = field(default_factory=list)
    assumptions_required: list[str] = field(default_factory=list)
    presets: list[str] = field(default_factory=list)

    def as_json(self) -> dict:
        def mode(blockers: list[Blocker]) -> dict:
            return {
                "eligible": not blockers,
                "blockers": [{"code": b.code, "detail": b.detail} for b in blockers],
            }

        return {
            "season_year": self.year,
            "ruleset": (
                {"code": self.ruleset.code, "version": self.ruleset.version}
                if self.ruleset
                else None
            ),
            "data": {
                "event_code": self.data.event_code,
                "auction_list_count": self.data.auction_list_count,
                "franchise_season_count": self.data.franchise_season_count,
                "franchises_without_purse": self.data.franchises_without_purse,
                "retained_expected": self.data.retained_expected,
                "retained_named": self.data.retained_named,
            },
            "historical": mode(self.historical),
            "simulation": mode(self.simulation)
            | {
                "assumptions_required": self.assumptions_required,
                "available_presets": self.presets,
                "results_label": "SIMULATED",
            },
        }


def season_data(db: Session, year: int) -> SeasonData:
    event = db.scalar(
        select(HistoricalAuctionEvent).where(HistoricalAuctionEvent.season_year == year)
    )
    listed = 0
    if event is not None:
        listed = (
            db.scalar(select(func.count()).where(PlayerAuctionRecord.event_id == event.id)) or 0
        )
    seasons = db.scalars(select(FranchiseSeason).where(FranchiseSeason.season_year == year)).all()
    named = (
        db.scalar(
            select(func.count()).where(
                FranchiseSeasonRoster.season_year == year,
                FranchiseSeasonRoster.acquisition_type.in_(("RETAINED", "TRADE")),
                FranchiseSeasonRoster.effective_to.is_(None),
            )
        )
        or 0
    )
    return SeasonData(
        event_code=event.code if event else None,
        auction_list_count=listed,
        franchise_season_count=len(seasons),
        franchises_without_purse=sum(1 for s in seasons if s.remaining_purse_paise is None),
        retained_expected=sum(s.retained_player_count for s in seasons),
        retained_named=named,
    )


def data_blockers(season: Season, data: SeasonData) -> list[Blocker]:
    """Season data problems that stop any auction, whatever the mode."""
    out = []
    if data.auction_list_count == 0:
        out.append(
            Blocker(
                "NO_PLAYER_POOL",
                f"No IPL {season.year} auction list is imported; players are never invented",
            )
        )
    if data.franchise_season_count == 0:
        out.append(Blocker("NO_FRANCHISE_RECORDS", f"No IPL {season.year} franchise purse records"))
    elif data.franchises_without_purse:
        out.append(
            Blocker(
                "PURSE_MISSING",
                f"{data.franchises_without_purse} franchise records have no verified purse",
            )
        )
    if data.retained_named != data.retained_expected:
        out.append(
            Blocker(
                "RETAINED_PLAYERS_UNNAMED",
                f"{data.retained_expected} retained players are counted but only "
                f"{data.retained_named} are named, so carry-over squads cannot be built",
            )
        )
    return out


def historical_data_blockers(season: Season, data: SeasonData) -> list[Blocker]:
    out = []
    if season.format_verification != "VERIFIED_OFFICIAL":
        out.append(
            Blocker(
                "FORMAT_UNVERIFIED",
                f"The {season.auction_format} format is {season.format_verification}",
            )
        )
    if season.data_status not in SOURCE_BACKED_DATA:
        out.append(Blocker("DATA_NOT_SOURCE_BACKED", f"Season data is {season.data_status}"))
    return out + data_blockers(season, data)


def rule_blockers(ruleset: Ruleset) -> list[Blocker]:
    missing = [r.key for r in ruleset.rules if r.essential and r.value is None]
    unverified = [r.key for r in ruleset.rules if r.essential and r.status not in VERIFIED_STATUSES]
    out = []
    if missing:
        out.append(Blocker("RULES_MISSING", "No verified value: " + ", ".join(missing)))
    if unverified:
        out.append(
            Blocker("RULES_UNVERIFIED", "Not officially confirmed: " + ", ".join(unverified))
        )
    return out


def configurable_keys() -> set[str]:
    """Rules a host may fill with a labelled simulation assumption."""
    return set(SIMULATION_ASSUMPTIONS_V1)


def unfillable_rule_blockers(ruleset: Ruleset) -> list[Blocker]:
    """Essential rules with no value that simulation is not allowed to assume."""
    keys = [
        r.key
        for r in ruleset.rules
        if r.essential and r.value is None and r.key not in configurable_keys()
    ]
    if not keys:
        return []
    return [
        Blocker(
            "RULES_MISSING_NOT_CONFIGURABLE",
            "No sourced value and not configurable in simulation: " + ", ".join(keys),
        )
    ]


def evaluate(db: Session, season: Season, ruleset: Ruleset | None = None) -> Eligibility:
    if ruleset is None:
        candidates = rulesets_for_season(season.year)
        ruleset = candidates[-1] if candidates else None
    data = season_data(db, season.year)
    result = Eligibility(year=season.year, ruleset=ruleset, data=data)
    result.historical = historical_data_blockers(season, data)
    result.simulation = data_blockers(season, data)
    if ruleset is None:
        none = Blocker("NO_RULESET", f"No ruleset is defined for IPL {season.year}")
        result.historical.append(none)
        result.simulation.append(none)
        return result
    result.historical += rule_blockers(ruleset)
    result.simulation += unfillable_rule_blockers(ruleset)
    result.assumptions_required = [
        r.key
        for r in ruleset.rules
        if r.essential and (r.value is None or r.status not in VERIFIED_STATUSES)
    ]
    result.presets = sorted(p for p, years in PRESET_SEASONS.items() if season.year in years)
    return result
