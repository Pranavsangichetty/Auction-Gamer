"""Deterministic simulation runner.

Loading is read-only and mirrors a live auction: the same ruleset resolution and assumption
merge as create_auction, the same season eligibility checks, the same carry-over squads and
purses as lock and the season's own auction list as the player pool. Nothing is written to any
auction table; the caller stores only a simulation_runs row.

Bidding reuses the live CFAI path: engine.decide for every choice, the Phase 4C fair rotation
for turn order and the authoritative validate_bid for every accepted bid. There is no second
bidding engine. The seed drives only the lot order and the personality assignment for
franchises without an explicit one, through one random.Random instance, so equal inputs and
seed give byte-identical results.
"""

import hashlib
import json
import random
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auctions import service
from app.auctions.bidding import BidContext, BidRejected, validate_bid
from app.auctions.rules import SIMULATION_ASSUMPTION, EffectiveRules, Ruleset, resolve_ruleset
from app.catalog.models import (
    Franchise,
    FranchiseSeason,
    FranchiseSeasonRoster,
    HistoricalAuctionEvent,
    Player,
    PlayerAuctionRecord,
    Season,
)
from app.cfai.context import age_on
from app.cfai.coordinator import _rotation
from app.cfai.engine import BID, ROLES, FranchiseState, LotState, PlayerProfile, decide
from app.cfai.personalities import PERSONALITIES, PERSONALITY_ORDER
from app.core.errors import AppError
from app.seasons import eligibility

ENGINE_VERSION = "SIM_V1"
# Fixed clock: decisions never depend on wall time, so results stay reproducible.
SIM_NOW = datetime(2000, 1, 1, tzinfo=UTC)
SIM_DEADLINE = SIM_NOW + timedelta(days=1)
MAX_BIDS_PER_LOT = 10_000  # safety stop; a lot normally closes far sooner


@dataclass(frozen=True)
class SimLot:
    list_sr_no: int
    player_id: str
    player_name: str
    primary_role: str | None
    capped_status: str | None
    is_overseas: bool
    reserve_price_paise: int
    age_years: int | None


@dataclass(frozen=True)
class SimFranchiseStart:
    code: str
    starting_purse_paise: int
    squad_roles: tuple[str | None, ...]
    overseas_count: int


@dataclass(frozen=True)
class SimInputs:
    season_year: int
    ruleset: Ruleset
    rules: EffectiveRules
    franchises: tuple[SimFranchiseStart, ...]
    lots: tuple[SimLot, ...]


@dataclass
class _Live:
    start: SimFranchiseStart
    personality: str
    seat: int
    remaining: int
    squad_roles: list = field(default_factory=list)
    overseas: int = 0
    bought: list = field(default_factory=list)
    passed: int = 0
    pass_reasons: Counter = field(default_factory=Counter)


# Loading -----------------------------------------------------------------------------------


def load_inputs(
    db: Session,
    season_year: int,
    ruleset_code: str | None,
    ruleset_version: int | None,
    preset: str | None,
    overrides: dict,
) -> SimInputs:
    """Read-only. Raises a clear AppError rather than filling any gap."""
    if db.get(Season, season_year) is None:
        raise AppError("SEASON_NOT_FOUND", f"IPL {season_year} is not in the season registry", 404)
    ruleset = resolve_ruleset(season_year, ruleset_code, ruleset_version)
    rules = service._effective(ruleset, "SIMULATION", preset, overrides)
    missing = rules.missing_essential(ruleset)
    if missing:
        raise AppError(
            "SIMULATION_RULES_INCOMPLETE",
            "Select a simulation assumption preset or supply rule_overrides for: "
            + ", ".join(missing),
            422,
        )
    event = db.scalar(
        select(HistoricalAuctionEvent).where(HistoricalAuctionEvent.season_year == season_year)
    )
    if event is None:
        raise AppError("SEASON_DATA_UNAVAILABLE", f"IPL {season_year} has no player pool", 409)
    gaps = eligibility.data_blockers(
        db.get(Season, season_year), eligibility.season_data(db, season_year)
    ) + eligibility.unfillable_rule_blockers(ruleset)
    if gaps:
        raise AppError(
            "SEASON_DATA_INCOMPLETE",
            f"IPL {season_year} cannot be simulated yet: " + "; ".join(b.detail for b in gaps),
            409,
        )

    franchises = []
    rows = db.execute(
        select(Franchise, FranchiseSeason)
        .join(FranchiseSeason, FranchiseSeason.franchise_id == Franchise.id)
        .where(Franchise.is_active.is_(True), FranchiseSeason.season_year == season_year)
        .order_by(Franchise.code)
    ).all()
    for franchise, fs in rows:
        if fs.remaining_purse_paise is None:
            raise AppError("SEASON_DATA_INCOMPLETE", f"{franchise.code} has no verified purse", 409)
        roster = db.execute(
            select(FranchiseSeasonRoster.is_overseas, Player.primary_role)
            .join(Player, Player.id == FranchiseSeasonRoster.player_id)
            .where(
                FranchiseSeasonRoster.franchise_id == franchise.id,
                FranchiseSeasonRoster.season_year == season_year,
                FranchiseSeasonRoster.acquisition_type.in_(("RETAINED", "TRADE")),
                FranchiseSeasonRoster.effective_to.is_(None),
            )
            .order_by(FranchiseSeasonRoster.player_id)
        ).all()
        if len(roster) != fs.retained_player_count:
            raise AppError("DATA_INCONSISTENT", f"{franchise.code} roster mismatch", 409)
        franchises.append(
            SimFranchiseStart(
                code=franchise.code,
                starting_purse_paise=fs.remaining_purse_paise,
                squad_roles=tuple(role for _, role in roster),
                overseas_count=sum(1 for overseas, _ in roster if overseas),
            )
        )

    lots = []
    for rec, player in db.execute(
        select(PlayerAuctionRecord, Player)
        .join(Player, Player.id == PlayerAuctionRecord.player_id)
        .where(PlayerAuctionRecord.event_id == event.id)
        .order_by(PlayerAuctionRecord.list_sr_no, PlayerAuctionRecord.id)
    ).all():
        if player.is_overseas is None:
            raise AppError("DATA_INCONSISTENT", "A lot player has unknown overseas status", 409)
        lots.append(
            SimLot(
                list_sr_no=rec.list_sr_no or 0,
                player_id=str(player.id),
                player_name=player.full_name,
                primary_role=player.primary_role,
                capped_status=rec.capped_status,
                is_overseas=player.is_overseas,
                reserve_price_paise=rec.reserve_price_paise,
                age_years=age_on(player.date_of_birth, event.held_on),
            )
        )
    return SimInputs(season_year, ruleset, rules, tuple(franchises), tuple(lots))


# Running -----------------------------------------------------------------------------------


def _assign(codes: list[str], explicit: dict[str, str], rng: random.Random) -> dict[str, str]:
    """Explicit assignments win; the rest cycle through a seeded shuffle of all six."""
    order = list(PERSONALITY_ORDER)
    rng.shuffle(order)
    out, i = {}, 0
    for code in codes:
        if code in explicit:
            out[code] = explicit[code]
        else:
            out[code] = order[i % len(order)]
            i += 1
    return out


def _state(f: _Live) -> FranchiseState:
    return FranchiseState(
        franchise_id=f.start.code,
        remaining_purse_paise=f.remaining,
        squad_count=len(f.squad_roles),
        overseas_count=f.overseas,
        squad_roles=tuple(f.squad_roles),
    )


def _profile(lot: SimLot) -> PlayerProfile:
    return PlayerProfile(
        lot.player_id,
        lot.primary_role,
        lot.capped_status,
        lot.is_overseas,
        lot.reserve_price_paise,
        lot.age_years,
    )


def _run_lot(rules, lot: SimLot, lot_number: int, live: dict[str, _Live]) -> dict:
    seats = [SimpleNamespace(id=f.start.code, seat_number=f.seat) for f in live.values()]
    player = _profile(lot)
    price, leader, bids = None, None, 0
    last: dict[str, tuple[str, ...]] = {}
    while bids < MAX_BIDS_PER_LOT:
        placed = False
        for seat in _rotation(seats, leader, lot_number):
            f = live[seat.id]
            if seat.id == leader:
                continue
            d = decide(
                rules,
                player,
                _state(f),
                LotState("BIDDING_OPEN", "BIDDING", price, leader),
                PERSONALITIES[f.personality],
            )
            last[seat.id] = d.reason_codes
            if d.action != BID:
                continue
            # The authoritative validator must accept every simulated bid as well.
            validate_bid(
                rules,
                BidContext(
                    "BIDDING_OPEN", "L", "L", "BIDDING", bids, SIM_DEADLINE, lot.is_overseas,
                    lot.reserve_price_paise, price, leader, seat.id, len(f.squad_roles),
                    f.overseas, f.remaining, d.amount_paise, bids, SIM_NOW,
                ),
            )  # fmt: skip
            price, leader, bids, placed = d.amount_paise, seat.id, bids + 1, True
            break
        if not placed:
            break
    for code, f in live.items():
        if code != leader:
            f.passed += 1
            if code in last:
                f.pass_reasons[last[code][0]] += 1
    if leader is None:
        return {"player_id": lot.player_id, "outcome": "UNSOLD", "bids": 0}
    winner = live[leader]
    winner.remaining -= price
    winner.squad_roles.append(lot.primary_role)
    winner.overseas += 1 if lot.is_overseas else 0
    winner.bought.append({"player_id": lot.player_id, "price_paise": price})
    return {
        "player_id": lot.player_id,
        "player_name": lot.player_name,
        "outcome": "SOLD",
        "franchise_code": leader,
        "price_paise": price,
        "bids": bids,
    }


def run(
    inputs: SimInputs,
    seed: int,
    personalities: dict[str, str] | None = None,
    lot_limit: int | None = None,
) -> dict:
    """Pure and deterministic: same inputs and seed, same result dictionary."""
    explicit = personalities or {}
    codes = [f.code for f in inputs.franchises]
    unknown = sorted(set(explicit) - set(codes))
    if unknown:
        raise AppError("UNKNOWN_FRANCHISE", f"Not in IPL {inputs.season_year}: {unknown}", 422)
    bad = sorted(v for v in explicit.values() if v not in PERSONALITIES)
    if bad:
        raise AppError("UNKNOWN_PERSONALITY", f"Unknown personalities: {bad}", 422)

    rng = random.Random(seed)  # noqa: S311 (reproducible seeding, not security)
    assigned = _assign(codes, explicit, rng)
    order = list(inputs.lots)
    rng.shuffle(order)
    if lot_limit is not None:
        order = order[:lot_limit]
    live = {
        f.code: _Live(
            start=f,
            personality=assigned[f.code],
            seat=i,
            remaining=f.starting_purse_paise,
            squad_roles=list(f.squad_roles),
            overseas=f.overseas_count,
        )
        for i, f in enumerate(inputs.franchises, start=1)
    }

    lots_out, number = [], 0
    rounds = [order]
    for round_no, round_lots in enumerate(rounds, start=1):
        unsold = []
        for lot in round_lots:
            number += 1
            try:
                outcome = _run_lot(inputs.rules, lot, number, live)
            except BidRejected as exc:  # would mean CFAI and the validator disagree
                raise AppError(
                    "SIMULATION_ENGINE_ERROR", f"Validator rejected: {exc.code}", 500
                ) from exc
            outcome["round"] = round_no
            lots_out.append(outcome)
            if outcome["outcome"] == "UNSOLD":
                unsold.append(lot)
        # One accelerated round, only when the effective rules allow re-entry.
        if round_no == 1 and unsold and inputs.rules.get("unsold_rerun_allowed"):
            rounds.append(unsold)

    return {
        "engine_version": ENGINE_VERSION,
        "lots": lots_out,
        "franchises": [_metrics(f) for f in live.values()],
        "comparison": _compare(live.values()),
    }


# Metrics -----------------------------------------------------------------------------------


def _metrics(f: _Live) -> dict:
    spent = sum(b["price_paise"] for b in f.bought)
    roles = Counter(r if r in ROLES else "UNKNOWN" for r in f.squad_roles)
    return {
        "franchise_code": f.start.code,
        "personality": f.personality,
        "players_acquired": len(f.bought),
        "total_spent_paise": spent,
        "starting_purse_paise": f.start.starting_purse_paise,
        "remaining_purse_paise": f.remaining,
        "squad_size": len(f.squad_roles),
        "carry_over_count": len(f.start.squad_roles),
        "squad_composition": {r: roles.get(r, 0) for r in (*ROLES, "UNKNOWN")},
        "roles_covered": sum(1 for r in ROLES if roles.get(r, 0) > 0),
        "overseas_count": f.overseas,
        "overseas_acquired": f.overseas - f.start.overseas_count,
        "average_purchase_price_paise": spent // len(f.bought) if f.bought else None,
        "players_passed_on": f.passed,
        "pass_reasons": dict(sorted(f.pass_reasons.items())),
    }


def _compare(franchises) -> list[dict]:
    groups: dict[str, list[dict]] = {}
    for f in franchises:
        groups.setdefault(f.personality, []).append(_metrics(f))
    out = []
    for code in PERSONALITY_ORDER:
        rows = groups.get(code)
        if not rows:
            continue
        n = len(rows)
        acquired = sum(r["players_acquired"] for r in rows)
        spent = sum(r["total_spent_paise"] for r in rows)
        out.append(
            {
                "personality": code,
                "franchises": sorted(r["franchise_code"] for r in rows),
                "players_acquired": acquired,
                "total_spent_paise": spent,
                "remaining_purse_paise": sum(r["remaining_purse_paise"] for r in rows),
                "average_purchase_price_paise": spent // acquired if acquired else None,
                "average_roles_covered_bp": sum(r["roles_covered"] for r in rows) * 10_000 // n,
                "overseas_acquired": sum(r["overseas_acquired"] for r in rows),
                "players_passed_on": sum(r["players_passed_on"] for r in rows),
            }
        )
    return out


def summary_of(inputs: SimInputs, results: dict) -> dict:
    lots = results["lots"]
    assumed = sorted(k for k, s in inputs.rules.status.items() if s == SIMULATION_ASSUMPTION)
    sold_ids = {x["player_id"] for x in lots if x["outcome"] == "SOLD"}
    return {
        "season_year": inputs.season_year,
        "ruleset": {"code": inputs.ruleset.code, "version": inputs.ruleset.version},
        "rule_mode": "SIMULATION",
        "simulation_assumptions": assumed,
        "historically_accurate": False,
        "lots_presented": len(lots),
        "players_sold": len(sold_ids),
        "players_unsold": len({x["player_id"] for x in lots} - sold_ids),
        "total_spent_paise": sum(x.get("price_paise", 0) for x in lots),
    }


def result_hash(results: dict) -> str:
    return hashlib.sha256(json.dumps(results, sort_keys=True).encode()).hexdigest()
