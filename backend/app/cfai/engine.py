"""CFAI core decision engine (Phase 4A). Pure, deterministic and integer-paise only.

The engine answers one question for one AI franchise and one open lot: bid the next legal
amount or pass, and up to what maximum. It never writes to the database and never calls an
LLM. Every decision carries stable reason codes so it can be explained and tested.

Auction rules come only from the auction's frozen EffectiveRules. Valuation factors are CFAI
tuning (how an AI values players) rather than auction rules. They live in ValuationConfig. Player
value is derived only from attributes the catalogue actually holds: reserve price, capped
status, primary role and overseas status, plus age where a date of birth is recorded. No
statistic is invented; if a required attribute
or rule is missing the decision is a safe PASS naming what is missing.
"""

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from app.auctions.bidding import max_affordable_bid
from app.auctions.rules import SIMULATION_ASSUMPTION, EffectiveRules, next_bid_amount
from app.core.errors import AppError

BID = "BID"
PASS = "PASS"  # noqa: S105 (a decision, not a password)
BP = 10_000  # basis points: 10_000 bp == 1.0x

ROLES = ("BATTER", "BOWLER", "ALL_ROUNDER", "WICKETKEEPER")
CAPPED_STATUSES = ("CAPPED", "UNCAPPED", "ASSOCIATE")

# Rules the engine cannot decide without. squad_min and purse_reserve_per_open_slot are
# optional: when absent no reserve is protected, exactly as the bid validator behaves.
REQUIRED_RULES = ("squad_max", "overseas_squad_max", "no_overspend", "bid_increment_ladder")

# Reason codes ------------------------------------------------------------------------------
# PASS: safety and missing data
AUCTION_NOT_ACCEPTING_BIDS = "AUCTION_NOT_ACCEPTING_BIDS"
LOT_NOT_OPEN = "LOT_NOT_OPEN"
ALREADY_LEADING = "ALREADY_LEADING"
RULE_MISSING = "RULE_MISSING"
OVERSPEND_RULE_NOT_ENFORCED = "OVERSPEND_RULE_NOT_ENFORCED"
PLAYER_ROLE_UNKNOWN = "PLAYER_ROLE_UNKNOWN"
PLAYER_CAPPED_STATUS_UNKNOWN = "PLAYER_CAPPED_STATUS_UNKNOWN"
PLAYER_OVERSEAS_STATUS_UNKNOWN = "PLAYER_OVERSEAS_STATUS_UNKNOWN"
RESERVE_PRICE_INVALID = "RESERVE_PRICE_INVALID"
FRANCHISE_STATE_INVALID = "FRANCHISE_STATE_INVALID"
# PASS: constraints
SQUAD_FULL = "SQUAD_FULL"
OVERSEAS_LIMIT_REACHED = "OVERSEAS_LIMIT_REACHED"
PURSE_INSUFFICIENT = "PURSE_INSUFFICIENT"
PURSE_RESERVE_PROTECTED = "PURSE_RESERVE_PROTECTED"
# PASS: walk-away
PRICE_EXCEEDS_VALUATION = "PRICE_EXCEEDS_VALUATION"
PRICE_EXCEEDS_PURSE_SHARE = "PRICE_EXCEEDS_PURSE_SHARE"
# BID
WITHIN_MAX_JUSTIFIED_BID = "WITHIN_MAX_JUSTIFIED_BID"
# Informational (either action)
ROLE_GAP = "ROLE_GAP"
ROLE_SURPLUS = "ROLE_SURPLUS"
YOUTH_PREMIUM = "YOUTH_PREMIUM"
AGE_UNKNOWN_NO_YOUTH_PREMIUM = "AGE_UNKNOWN_NO_YOUTH_PREMIUM"
RESERVE_RULE_NOT_CONFIGURED = "RESERVE_RULE_NOT_CONFIGURED"
RULES_INCLUDE_SIMULATION_ASSUMPTIONS = "RULES_INCLUDE_SIMULATION_ASSUMPTIONS"


@dataclass(frozen=True)
class ValuationConfig:
    """CFAI tuning. Labelled engine defaults, not IPL rules and not owner-approved.

    Multipliers are integer basis points so valuations stay exact in paise.
    """

    code: str = "CFAI_BASELINE_V1"
    capped_bp: Any = field(
        default_factory=lambda: MappingProxyType(
            {"CAPPED": 30_000, "UNCAPPED": 15_000, "ASSOCIATE": 12_000}
        )
    )
    # Neutral by default: without verified performance data no role is worth more per se.
    role_bp: Any = field(default_factory=lambda: MappingProxyType({r: BP for r in ROLES}))
    # Squad shape this AI aims for. Strategy, not a rule; it only shifts valuation.
    role_targets: Any = field(
        default_factory=lambda: MappingProxyType(
            {"BATTER": 6, "BOWLER": 6, "ALL_ROUNDER": 4, "WICKETKEEPER": 2}
        )
    )
    role_gap_bp: int = 12_500
    role_surplus_bp: int = 6_000
    overseas_bp: int = BP
    # Never commit more than this share of spendable purse on one player.
    max_purse_share_bp: int = 3_000
    # Optional youth premium. Applied only when the player's age is known; never guessed.
    youth_max_age: int | None = None
    youth_bp: int = BP

    def as_json(self) -> dict:
        return {
            "code": self.code,
            "capped_bp": dict(self.capped_bp),
            "role_bp": dict(self.role_bp),
            "role_targets": dict(self.role_targets),
            "role_gap_bp": self.role_gap_bp,
            "role_surplus_bp": self.role_surplus_bp,
            "overseas_bp": self.overseas_bp,
            "max_purse_share_bp": self.max_purse_share_bp,
            "youth_max_age": self.youth_max_age,
            "youth_bp": self.youth_bp,
        }


DEFAULT_CONFIG = ValuationConfig()


@dataclass(frozen=True)
class PlayerProfile:
    player_id: str
    primary_role: str | None
    capped_status: str | None
    is_overseas: bool | None
    reserve_price_paise: int | None
    # Whole years on the auction date, from a recorded date of birth; None when unknown.
    age_years: int | None = None


@dataclass(frozen=True)
class FranchiseState:
    franchise_id: str
    remaining_purse_paise: int
    squad_count: int
    overseas_count: int
    # Primary role of each player already in the squad; None where the catalogue lacks it.
    squad_roles: tuple[str | None, ...] = ()


@dataclass(frozen=True)
class LotState:
    auction_status: str
    lot_status: str
    current_bid_paise: int | None
    leading_franchise_id: str | None


@dataclass(frozen=True)
class Decision:
    action: str
    amount_paise: int | None
    max_justified_bid_paise: int
    valuation_paise: int
    reason_codes: tuple[str, ...]
    details: dict

    def as_json(self) -> dict:
        return {
            "action": self.action,
            "amount_paise": self.amount_paise,
            "max_justified_bid_paise": self.max_justified_bid_paise,
            "valuation_paise": self.valuation_paise,
            "reason_codes": list(self.reason_codes),
            "details": self.details,
        }


# Valuation ---------------------------------------------------------------------------------


def role_gaps(franchise: FranchiseState, config: ValuationConfig) -> dict[str, int]:
    """Target minus current count per role (negative means surplus). Unknown roles are ignored."""
    counts = {r: 0 for r in ROLES}
    for role in franchise.squad_roles:
        if role in counts:
            counts[role] += 1
    return {r: config.role_targets.get(r, 0) - counts[r] for r in ROLES}


def player_valuation(
    player: PlayerProfile, franchise: FranchiseState, config: ValuationConfig = DEFAULT_CONFIG
) -> tuple[int, tuple[str, ...]]:
    """Worth of this player to this franchise in paise, plus the role reason code.

    reserve * capped * role * need * overseas, all integer basis points, floored once.
    The caller must have checked that the player's attributes are present.
    """
    gap = role_gaps(franchise, config)[player.primary_role]
    need_bp, code = (
        (config.role_gap_bp, ROLE_GAP) if gap > 0 else (config.role_surplus_bp, ROLE_SURPLUS)
    )
    overseas_bp = config.overseas_bp if player.is_overseas else BP
    codes = [code]
    youth_bp = BP
    if config.youth_max_age is not None:
        if player.age_years is None:
            codes.append(AGE_UNKNOWN_NO_YOUTH_PREMIUM)
        elif player.age_years <= config.youth_max_age:
            youth_bp = config.youth_bp
            codes.append(YOUTH_PREMIUM)
    numerator = (
        player.reserve_price_paise
        * config.capped_bp[player.capped_status]
        * config.role_bp[player.primary_role]
        * need_bp
        * overseas_bp
        * youth_bp
    )
    return numerator // BP**5, tuple(codes)


# Decision ----------------------------------------------------------------------------------


def _pass(codes, details, valuation=0, max_bid=0) -> Decision:
    return Decision(PASS, None, max_bid, valuation, tuple(codes), details)


def _missing_data(rules: EffectiveRules, player: PlayerProfile, franchise: FranchiseState):
    codes, missing = [], []
    for key in REQUIRED_RULES:
        if rules.get(key) is None:
            missing.append(key)
    if missing:
        codes.append(RULE_MISSING)
    elif rules.get("no_overspend") is not True:
        codes.append(OVERSPEND_RULE_NOT_ENFORCED)
    if player.primary_role not in ROLES:
        codes.append(PLAYER_ROLE_UNKNOWN)
    if player.capped_status not in CAPPED_STATUSES:
        codes.append(PLAYER_CAPPED_STATUS_UNKNOWN)
    if player.is_overseas is None:
        codes.append(PLAYER_OVERSEAS_STATUS_UNKNOWN)
    reserve = player.reserve_price_paise
    if not isinstance(reserve, int) or isinstance(reserve, bool) or reserve <= 0:
        codes.append(RESERVE_PRICE_INVALID)
    if (
        franchise.remaining_purse_paise < 0
        or franchise.squad_count < 0
        or franchise.overseas_count < 0
        or franchise.overseas_count > franchise.squad_count
    ):
        codes.append(FRANCHISE_STATE_INVALID)
    return codes, missing


def decide(
    rules: EffectiveRules,
    player: PlayerProfile,
    franchise: FranchiseState,
    lot: LotState,
    config: ValuationConfig = DEFAULT_CONFIG,
) -> Decision:
    """BID the next legal amount or PASS, with reason codes. Same inputs, same decision."""
    details: dict = {"config": config.code}
    rule_status = getattr(rules, "status", {}) or {}
    assumed = sorted(k for k, s in rule_status.items() if s == SIMULATION_ASSUMPTION)
    info = [RULES_INCLUDE_SIMULATION_ASSUMPTIONS] if assumed else []
    if assumed:
        details["simulation_assumptions"] = assumed

    if lot.auction_status != "BIDDING_OPEN":
        return _pass([AUCTION_NOT_ACCEPTING_BIDS, *info], details)
    if lot.lot_status != "BIDDING":
        return _pass([LOT_NOT_OPEN, *info], details)
    if lot.leading_franchise_id is not None and lot.leading_franchise_id == franchise.franchise_id:
        return _pass([ALREADY_LEADING, *info], details)

    codes, missing = _missing_data(rules, player, franchise)
    if codes:
        if missing:
            details["missing_rules"] = missing
        return _pass([*codes, *info], details)

    if franchise.squad_count >= rules.get("squad_max"):
        return _pass([SQUAD_FULL, *info], details)
    if player.is_overseas and franchise.overseas_count >= rules.get("overseas_squad_max"):
        return _pass([OVERSEAS_LIMIT_REACHED, *info], details)

    try:
        next_bid = next_bid_amount(rules, lot.current_bid_paise, player.reserve_price_paise)
    except AppError:
        details["missing_rules"] = ["bid_increment_ladder"]
        return _pass([RULE_MISSING, *info], details)
    details["next_bid_paise"] = next_bid

    reserve_configured = bool(rules.get("squad_min")) and bool(
        rules.get("purse_reserve_per_open_slot")
    )
    if not reserve_configured:
        info.append(RESERVE_RULE_NOT_CONFIGURED)
    affordable = max_affordable_bid(rules, franchise.remaining_purse_paise, franchise.squad_count)
    details["affordable_paise"] = affordable
    details["protected_reserve_paise"] = franchise.remaining_purse_paise - affordable

    valuation, role_codes = player_valuation(player, franchise, config)
    share_cap = affordable * config.max_purse_share_bp // BP
    max_bid = min(valuation, share_cap, affordable)
    details["purse_share_cap_paise"] = share_cap
    tail = [*role_codes, *info]

    if next_bid > franchise.remaining_purse_paise:
        return _pass([PURSE_INSUFFICIENT, *tail], details, valuation, max_bid)
    if next_bid > affordable:
        return _pass([PURSE_RESERVE_PROTECTED, *tail], details, valuation, max_bid)
    if next_bid > valuation:
        return _pass([PRICE_EXCEEDS_VALUATION, *tail], details, valuation, max_bid)
    if next_bid > share_cap:
        return _pass([PRICE_EXCEEDS_PURSE_SHARE, *tail], details, valuation, max_bid)
    return Decision(BID, next_bid, max_bid, valuation, (WITHIN_MAX_JUSTIFIED_BID, *tail), details)
