"""Versioned auction rulesets.

A ruleset is an ordered list of rule definitions. Each rule carries its value, source and
verification status. A value is never invented: rules without an official source are
UNCONFIRMED with value None. An auction can only run once every engine-essential rule has a
value, which for unconfirmed rules means the host explicitly selects a simulation assumption.
Such an auction is labelled SIMULATION and can never be marked historically accurate.
"""

import hashlib
import json
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from app.core.errors import AppError

LAKH = 10_000_000  # paise
CRORE = 100 * LAKH

OFFICIAL = "OFFICIAL"
OFFICIAL_DERIVED = "OFFICIAL_DERIVED"
SECONDARY = "SECONDARY"
UNCONFIRMED = "UNCONFIRMED"
SIMULATION_ASSUMPTION = "SIMULATION_ASSUMPTION"
VERIFIED_STATUSES = {OFFICIAL, OFFICIAL_DERIVED}

SRC_RETENTION = "https://www.iplt20.com/news/article/tata-ipl-2026-player-retentions-announced"
SRC_LIST = "https://www.iplt20.com/news/article/tata-ipl-2026-player-auction-list-announced"
SRC_OVERVIEW = "https://www.iplt20.com/auction/2026"
SRC_REGULATIONS = (
    "https://www.iplt20.com/news/article/"
    "ipl-governing-council-announces-tata-ipl-player-regulations-2025-27"
)
SRC_MI = (
    "https://www.mumbaiindians.com/amp/news/"
    "ipl-2026-auction-purse-slots-everything-you-need-to-know-mumbai-indians-cricket"
)
SRC_PLAYING_CONDITIONS = (
    "https://documents.iplt20.com/bcci/documents/"
    "1774265031558_TATA_IPL_2026_Match_Playing_Conditions.pdf"
)


@dataclass(frozen=True)
class Rule:
    rule_id: str
    key: str
    description: str
    value: Any
    unit: str
    status: str
    source_url: str | None
    effective_season: int
    essential: bool  # the engine cannot run without a value
    register_ref: str  # row in docs/AUCTION_RULES.md
    note: str = ""

    @property
    def officially_confirmed(self) -> bool:
        return self.status in VERIFIED_STATUSES


@dataclass(frozen=True)
class Ruleset:
    code: str
    version: int
    season: int
    title: str
    rules: tuple[Rule, ...]

    def as_json(self) -> dict:
        return {
            "code": self.code,
            "version": self.version,
            "season": self.season,
            "title": self.title,
            "rules": [asdict(r) for r in self.rules],
        }

    def sha256(self) -> str:
        return hashlib.sha256(json.dumps(self.as_json(), sort_keys=True).encode()).hexdigest()


S = 2026
IPL_2026_MINI_HISTORICAL_V1 = Ruleset(
    code="IPL_2026_MINI_HISTORICAL",
    version=1,
    season=S,
    title="IPL 2026 mini-auction (historical, verified rules only)",
    rules=(
        Rule(
            "R-02",
            "franchise_count",
            "Franchises in the auction",
            10,
            "count",
            OFFICIAL,
            SRC_RETENTION,
            S,
            True,
            "R-02",
        ),
        Rule(
            "R-03",
            "squad_max",
            "Maximum squad size per franchise",
            25,
            "players",
            OFFICIAL,
            SRC_RETENTION,
            S,
            True,
            "R-03",
        ),
        Rule(
            "R-04",
            "squad_min",
            "Minimum squad size per franchise",
            None,
            "players",
            UNCONFIRMED,
            None,
            S,
            False,
            "R-04",
            "Not stated in any retrieved official source.",
        ),
        Rule(
            "R-05",
            "overseas_squad_max",
            "Maximum overseas players in a squad",
            8,
            "players",
            OFFICIAL_DERIVED,
            SRC_RETENTION,
            S,
            True,
            "R-05",
            "Retained overseas plus overseas slots equals 8 for all ten franchises.",
        ),
        Rule(
            "R-06",
            "overseas_xi_max",
            "Maximum overseas players in a playing XI",
            None,
            "players",
            UNCONFIRMED,
            SRC_PLAYING_CONDITIONS,
            S,
            False,
            "R-06",
            "Match eligibility only; not a bidding rule. Source PDF returned HTTP 403.",
        ),
        Rule(
            "R-07",
            "total_purse",
            "Total purse per franchise",
            125 * CRORE,
            "paise",
            OFFICIAL,
            SRC_OVERVIEW,
            S,
            True,
            "R-07",
        ),
        Rule(
            "R-08",
            "starting_purse_source",
            "Auction purse equals each franchise's verified remaining purse after retentions",
            "franchise_seasons.remaining_purse_paise",
            "reference",
            OFFICIAL,
            SRC_RETENTION,
            S,
            True,
            "R-08",
        ),
        Rule(
            "R-10",
            "no_overspend",
            "A franchise cannot commit more than its remaining purse",
            True,
            "boolean",
            OFFICIAL_DERIVED,
            SRC_RETENTION,
            S,
            True,
            "R-10",
        ),
        Rule(
            "R-11",
            "purse_reserve_per_open_slot",
            "Purse that must be kept per unfilled minimum-squad slot",
            None,
            "paise",
            UNCONFIRMED,
            None,
            S,
            False,
            "R-11",
        ),
        Rule(
            "R-12",
            "player_pool",
            "Eligible players are the official 2026 auction list",
            "player_auction_records(event=IPL_2026_MINI)",
            "reference",
            OFFICIAL,
            SRC_LIST,
            S,
            True,
            "R-12",
        ),
        Rule(
            "R-13",
            "reserve_price_brackets_lakh",
            "Published reserve price brackets",
            [30, 40, 50, 75, 100, 125, 150, 200],
            "lakh",
            OFFICIAL,
            SRC_LIST,
            S,
            True,
            "R-13",
            "Opening bid equals the player's reserve price.",
        ),
        Rule(
            "R-19",
            "rtm_enabled",
            "Right to Match cards",
            False,
            "boolean",
            SECONDARY,
            SRC_MI,
            S,
            False,
            "R-19",
            "No RTM in the 2026 mini-auction per franchise explainer.",
        ),
        Rule(
            "R-20",
            "replacements_enabled",
            "Replacement player signings during the auction",
            False,
            "boolean",
            UNCONFIRMED,
            None,
            S,
            False,
            "R-20",
            "Out of auction scope; not modelled.",
        ),
        Rule(
            "R-21",
            "bid_increment_ladder",
            "Bid increments as [from_amount_paise, increment_paise] bands",
            None,
            "paise bands",
            UNCONFIRMED,
            None,
            S,
            True,
            "R-21",
        ),
        Rule(
            "R-21b",
            "jump_bids_allowed",
            "Whether a bid may skip the next increment",
            None,
            "boolean",
            UNCONFIRMED,
            None,
            S,
            True,
            "R-21",
        ),
        Rule(
            "R-22",
            "lot_order",
            "Lot presentation order",
            "auction_list_serial",
            "reference",
            SECONDARY,
            SRC_MI,
            S,
            False,
            "R-22",
            "Official auction list serial order (sets of capped batters first).",
        ),
        Rule(
            "R-23",
            "unsold_rerun_allowed",
            "Unsold players may be re-presented in a later round",
            None,
            "boolean",
            UNCONFIRMED,
            SRC_MI,
            S,
            True,
            "R-23",
            "Accelerated rounds are described only by a franchise explainer.",
        ),
        Rule(
            "R-24a",
            "lot_open_seconds",
            "Seconds a lot stays open with no bid",
            None,
            "seconds",
            UNCONFIRMED,
            None,
            S,
            True,
            "R-24",
        ),
        Rule(
            "R-24b",
            "bid_reset_seconds",
            "Seconds the clock resets to after each bid",
            None,
            "seconds",
            UNCONFIRMED,
            None,
            S,
            True,
            "R-24",
        ),
    ),
)

# Engine defaults offered for simulation only. These are NOT official values and are not
# owner-approved yet. Selecting this preset labels the auction SIMULATION.
SIMULATION_ASSUMPTIONS_V1: dict[str, Any] = {
    "squad_min": 18,
    "overseas_xi_max": 4,
    "purse_reserve_per_open_slot": 30 * LAKH,
    "bid_increment_ladder": [
        [0, 5 * LAKH],
        [1 * CRORE, 10 * LAKH],
        [2 * CRORE, 20 * LAKH],
        [5 * CRORE, 25 * LAKH],
    ],
    "jump_bids_allowed": False,
    "unsold_rerun_allowed": True,
    "lot_open_seconds": 30,
    "bid_reset_seconds": 15,
}
SIMULATION_PRESETS = {"IPL_2026_SIM_ASSUMPTIONS_V1": SIMULATION_ASSUMPTIONS_V1}
# A preset is only offered for the seasons it was written for.
PRESET_SEASONS = {"IPL_2026_SIM_ASSUMPTIONS_V1": frozenset({2026})}


def _season_ruleset(
    year: int, fmt: str, title: str, known: dict[str, tuple[Any, str, str]], note: str
) -> Ruleset:
    """A ruleset for a season whose rules have not been reviewed in full.

    Every rule from the 2026 template is present so seasons are comparable, but values are
    never copied across seasons: each is None and UNCONFIRMED unless `known` gives a value with
    its own source for this season. Nothing here makes a season historically playable.
    """
    rules = []
    for r in IPL_2026_MINI_HISTORICAL_V1.rules:
        if r.key in known:
            value, status, source = known[r.key]
            rules.append(
                Rule(
                    r.rule_id,
                    r.key,
                    r.description,
                    value,
                    r.unit,
                    status,
                    source,
                    year,
                    r.essential,
                    r.register_ref,
                )
            )
        else:
            rules.append(
                Rule(
                    r.rule_id,
                    r.key,
                    r.description,
                    None,
                    r.unit,
                    UNCONFIRMED,
                    None,
                    year,
                    r.essential,
                    r.register_ref,
                    note,
                )
            )
    return Ruleset(
        code=f"IPL_{year}_{fmt}", version=1, season=year, title=title, rules=tuple(rules)
    )


def _overview(year: int) -> str:
    return f"https://www.iplt20.com/auction/{year}"


NOT_REVIEWED = "Not yet reviewed against an official source for this season."
SEASON_RULESETS_V1 = (
    _season_ruleset(
        2022,
        "MEGA",
        "IPL 2022 mega auction (rules not yet reviewed)",
        {"franchise_count": (10, OFFICIAL, _overview(2022))},
        NOT_REVIEWED,
    ),
    _season_ruleset(
        2023,
        "MINI",
        "IPL 2023 player auction (rules not yet reviewed)",
        {"franchise_count": (10, OFFICIAL, _overview(2023))},
        NOT_REVIEWED,
    ),
    _season_ruleset(
        2024,
        "MINI",
        "IPL 2024 player auction (rules not yet reviewed)",
        {
            "franchise_count": (10, OFFICIAL, _overview(2024)),
            "total_purse": (100 * CRORE, OFFICIAL, _overview(2024)),
        },
        NOT_REVIEWED,
    ),
    _season_ruleset(
        2025,
        "MEGA",
        "IPL 2025 mega auction (rules not yet reviewed)",
        {
            "franchise_count": (10, OFFICIAL, _overview(2025)),
            "total_purse": (120 * CRORE, OFFICIAL, _overview(2025)),
        },
        NOT_REVIEWED,
    ),
    _season_ruleset(
        2027,
        "CONFIGURABLE",
        "IPL 2027 (future or configurable; no official rules recorded)",
        {},
        "No official 2027 rule has been reviewed or recorded.",
    ),
)

SRC_2025_LIST = "https://www.iplt20.com/news/article/tata-ipl-2025-player-auction-list-announced"
SRC_2025_LIST_PDF = (
    "https://www.iplt20.com/cms/files/jot2qw8s50z1/6E2lO7kLr5D84oVOWK5ObY/"
    "528abc7f4c308e5454e22988a2081107/IPL_2025_Auction_List_Nov_19.pdf"
)

# Phase 3.2: version 2 adds values sourced while importing 2025. Version 1 is unchanged, so
# anything created with it keeps exactly the rules it had. RTM is recorded because the
# regulations state it; the engine does not model RTM.
IPL_2025_MEGA_V2 = replace(
    _season_ruleset(
        2025,
        "MEGA",
        "IPL 2025 mega auction (partly sourced, Phase 3.2)",
        {
            "franchise_count": (10, OFFICIAL, _overview(2025)),
            "total_purse": (120 * CRORE, OFFICIAL, SRC_REGULATIONS),
            "starting_purse_source": (
                "franchise_seasons.remaining_purse_paise",
                OFFICIAL_DERIVED,
                _overview(2025),
            ),
            "player_pool": (
                "player_auction_records(event=IPL_2025_MEGA)",
                OFFICIAL,
                SRC_2025_LIST_PDF,
            ),
            "reserve_price_brackets_lakh": (
                [30, 40, 50, 75, 100, 125, 150, 200],
                OFFICIAL,
                SRC_2025_LIST,
            ),
            "rtm_enabled": (True, OFFICIAL, SRC_REGULATIONS),
        },
        NOT_REVIEWED,
    ),
    version=2,
)

RULESETS = {
    (r.code, r.version): r
    for r in (IPL_2026_MINI_HISTORICAL_V1, *SEASON_RULESETS_V1, IPL_2025_MEGA_V2)
}
# Kept for backward compatibility: requests without a season use IPL 2026.
DEFAULT_SEASON = 2026
DEFAULT_RULESET = IPL_2026_MINI_HISTORICAL_V1


def rulesets_for_season(year: int) -> list[Ruleset]:
    return sorted((r for r in RULESETS.values() if r.season == year), key=lambda r: r.version)


def resolve_ruleset(year: int, code: str | None, version: int | None) -> Ruleset:
    """The requested ruleset, or the newest one for the season. Never crosses seasons."""
    if code is None:
        candidates = rulesets_for_season(year)
        if version is not None:
            candidates = [r for r in candidates if r.version == version]
        if not candidates:
            raise AppError("RULESET_NOT_FOUND", f"No ruleset is defined for IPL {year}", 422)
        return candidates[-1]
    matches = [r for r in RULESETS.values() if r.code == code]
    if not matches:
        raise AppError("RULESET_NOT_FOUND", f"Unknown ruleset '{code}'", 422)
    if matches[0].season != year:
        raise AppError(
            "RULESET_SEASON_MISMATCH",
            f"Ruleset '{code}' belongs to IPL {matches[0].season}, not IPL {year}",
            422,
        )
    if version is None:
        return max(matches, key=lambda r: r.version)
    ruleset = RULESETS.get((code, version))
    if ruleset is None:
        raise AppError("RULESET_NOT_FOUND", f"Ruleset '{code}' has no version {version}", 422)
    return ruleset


def ruleset_verification(ruleset: Ruleset) -> str:
    essential = [r for r in ruleset.rules if r.essential]
    verified = [r for r in essential if r.officially_confirmed and r.value is not None]
    if len(verified) == len(essential):
        return "VERIFIED"
    return "PARTIALLY_VERIFIED" if verified else "UNVERIFIED"


def historically_eligible(ruleset: Ruleset) -> bool:
    return ruleset_verification(ruleset) == "VERIFIED"


@dataclass
class EffectiveRules:
    """The frozen rule values an auction actually runs with, plus their provenance."""

    values: dict[str, Any]
    status: dict[str, str]
    overrides: dict[str, Any] = field(default_factory=dict)

    def get(self, key: str) -> Any:
        return self.values.get(key)

    def missing_essential(self, ruleset: Ruleset) -> list[str]:
        return [r.key for r in ruleset.rules if r.essential and self.values.get(r.key) is None]

    def unverified_essential(self, ruleset: Ruleset) -> list[str]:
        return [
            r.key
            for r in ruleset.rules
            if r.essential and self.status[r.key] not in VERIFIED_STATUSES
        ]

    def as_json(self) -> dict:
        return {"values": self.values, "status": self.status, "overrides": self.overrides}

    @classmethod
    def from_json(cls, data: dict) -> "EffectiveRules":
        return cls(
            values=data["values"], status=data["status"], overrides=data.get("overrides", {})
        )


def validate_override(key: str, value: Any) -> Any:
    def positive_int(v, lo=1, hi=10_000):
        if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
            raise AppError("INVALID_RULE_VALUE", f"{key} must be an integer {lo} to {hi}", 422)
        return v

    if key in ("squad_min",):
        return positive_int(value, 1, 25)
    if key == "overseas_xi_max":
        return positive_int(value, 1, 11)
    if key in ("lot_open_seconds", "bid_reset_seconds"):
        return positive_int(value, 3, 600)
    if key == "purse_reserve_per_open_slot":
        return positive_int(value, 0, 5 * CRORE)
    if key in ("jump_bids_allowed", "unsold_rerun_allowed"):
        if not isinstance(value, bool):
            raise AppError("INVALID_RULE_VALUE", f"{key} must be true or false", 422)
        return value
    if key == "bid_increment_ladder":
        if not isinstance(value, list) or not value:
            raise AppError(
                "INVALID_RULE_VALUE", "bid_increment_ladder must be a non-empty list", 422
            )
        bands, last = [], -1
        for band in value:
            if (
                not isinstance(band, list)
                or len(band) != 2
                or not all(isinstance(x, int) and not isinstance(x, bool) for x in band)
            ):
                raise AppError(
                    "INVALID_RULE_VALUE", "Each band must be [from_paise, increment_paise]", 422
                )
            start, inc = band
            if start <= last or inc <= 0 or inc % LAKH:
                raise AppError(
                    "INVALID_RULE_VALUE",
                    "Bands must ascend and increments must be positive whole lakh",
                    422,
                )
            bands.append([start, inc])
            last = start
        if bands[0][0] != 0:
            raise AppError("INVALID_RULE_VALUE", "The first band must start at 0", 422)
        return bands
    raise AppError("RULE_NOT_CONFIGURABLE", f"Rule '{key}' cannot be overridden", 422)


def build_effective_rules(ruleset: Ruleset, overrides: dict[str, Any]) -> EffectiveRules:
    """Officially confirmed rules are never overridable; only missing values may be supplied."""
    values = {r.key: r.value for r in ruleset.rules}
    status = {r.key: r.status for r in ruleset.rules}
    accepted: dict[str, Any] = {}
    for key, value in overrides.items():
        rule = next((r for r in ruleset.rules if r.key == key), None)
        if rule is None:
            raise AppError("UNKNOWN_RULE", f"Unknown rule '{key}'", 422)
        if rule.officially_confirmed:
            raise AppError("RULE_LOCKED", f"'{key}' is officially confirmed and cannot change", 422)
        if rule.status == SECONDARY:
            raise AppError("RULE_LOCKED", f"'{key}' follows its documented source", 422)
        accepted[key] = validate_override(key, value)
        values[key] = accepted[key]
        status[key] = SIMULATION_ASSUMPTION
    return EffectiveRules(values=values, status=status, overrides=accepted)


def next_bid_amount(rules: EffectiveRules, current_bid: int | None, reserve: int) -> int:
    """The next legal bid. The opening bid is the reserve price."""
    if current_bid is None:
        return reserve
    ladder = rules.get("bid_increment_ladder")
    if not ladder:
        raise AppError("RULES_INCOMPLETE", "Bid increments are not configured", 409)
    increment = ladder[0][1]
    for start, inc in ladder:
        if current_bid >= start:
            increment = inc
    return current_bid + increment
