"""Final squads and results of a completed auction (Phase 9A).

A pure read. Everything is derived from the stored settlement records: squad entries, results,
lots and franchise balances written by the engine. Nothing is recalculated from current rules or
frontend state and nothing is written, so repeated requests return identical data.

Rules come from the auction's own frozen effective rules, which belong to its season. A rule
without a value is reported as UNAVAILABLE instead of being guessed.
"""

import uuid
from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auctions.models import (
    Auction,
    AuctionFranchiseBalance,
    AuctionLot,
    AuctionParticipant,
    AuctionResult,
    AuctionRuleset,
    AuctionSquadEntry,
)
from app.auctions.rules import VERIFIED_STATUSES, EffectiveRules
from app.catalog.models import Franchise, Player
from app.core.errors import AppError
from app.users.models import User

ROLES = ("BATTER", "BOWLER", "ALL_ROUNDER", "WICKETKEEPER")


def _require_final(auction: Auction) -> None:
    if auction.status == "CANCELLED":
        raise AppError(
            "AUCTION_CANCELLED", "This auction was cancelled and has no final results", 409
        )
    if auction.status != "COMPLETED":
        raise AppError(
            "RESULTS_NOT_FINAL",
            f"Final results are available once the auction is completed (now {auction.status})",
            409,
        )


def _check(rule: str, ok: bool | None, detail: str, rule_status: str | None = None) -> dict:
    status = "UNAVAILABLE" if ok is None else ("PASS" if ok else "FAIL")
    return {"rule": rule, "status": status, "detail": detail, "rule_status": rule_status}


def _limit_check(rules: EffectiveRules, key: str, actual: int, upper: bool) -> dict:
    limit = rules.get(key)
    rule_status = rules.status.get(key)
    if limit is None:
        return _check(key, None, "No value is recorded for this season's ruleset", rule_status)
    ok = actual <= limit if upper else actual >= limit
    word = "at most" if upper else "at least"
    return _check(key, ok, f"{actual} players, rule requires {word} {limit}", rule_status)


def validate_squad(rules: EffectiveRules, balance: AuctionFranchiseBalance, squad: list[dict]):
    """Hard checks fail the squad; observations are advisory and never change validity."""
    bought = [p for p in squad if p["source"] == "AUCTION"]
    spent = sum(p["price_paise"] or 0 for p in bought)
    ids = [p["player_id"] for p in squad]
    checks = [
        _limit_check(rules, "squad_max", balance.squad_count, upper=True),
        _limit_check(rules, "squad_min", balance.squad_count, upper=False),
        _limit_check(rules, "overseas_squad_max", balance.overseas_count, upper=True),
        _check(
            "purse_conserved",
            balance.remaining_purse_paise >= 0
            and balance.starting_purse_paise - balance.spent_paise == balance.remaining_purse_paise
            and balance.spent_paise == spent,
            "Spent equals the sum of purchase prices and remaining equals starting minus spent",
        ),
        _check(
            "squad_counts_match",
            len(squad) == balance.squad_count
            and sum(p["is_overseas"] for p in squad) == balance.overseas_count,
            "Squad and overseas counts match the stored squad entries",
        ),
        _check("no_duplicate_players", len(ids) == len(set(ids)), "Each player appears once"),
        _check(
            "role_composition",
            None,
            "No role composition rule is recorded for any season ruleset",
        ),
    ]
    roles = Counter(p["role"] or "UNKNOWN" for p in squad)
    observations = []
    for role in ROLES:
        if not roles.get(role):
            observations.append(f"No {role.replace('_', ' ').lower()} in the squad")
    if roles.get("UNKNOWN"):
        observations.append(f"{roles['UNKNOWN']} players have no recorded role")
    failed = [c["rule"] for c in checks if c["status"] == "FAIL"]
    return {
        "status": "INVALID" if failed else "VALID",
        "violations": failed,
        "unavailable_rules": [c["rule"] for c in checks if c["status"] == "UNAVAILABLE"],
        "checks": checks,
        "observations": observations,
    }


def build_final_results(db: Session, auction: Auction) -> dict:
    _require_final(auction)
    rules = EffectiveRules.from_json(auction.effective_rules)
    ruleset = db.get(AuctionRuleset, auction.ruleset_id)

    players = {}
    lots = db.scalars(
        select(AuctionLot)
        .where(AuctionLot.auction_id == auction.id)
        .order_by(AuctionLot.round, AuctionLot.lot_number)
    ).all()
    results = db.scalars(
        select(AuctionResult)
        .where(AuctionResult.auction_id == auction.id)
        .order_by(AuctionResult.created_at)
    ).all()
    entries = db.scalars(
        select(AuctionSquadEntry)
        .where(AuctionSquadEntry.auction_id == auction.id)
        .order_by(AuctionSquadEntry.created_at, AuctionSquadEntry.player_id)
    ).all()
    player_ids = {lot.player_id for lot in lots} | {e.player_id for e in entries}
    for p in db.scalars(select(Player).where(Player.id.in_(player_ids))):
        players[p.id] = p
    codes = {f.id: f for f in db.scalars(select(Franchise))}

    # One final outcome per player. A player re-presented in a later round has several lots,
    # so a sale anywhere wins, otherwise the latest round decides.
    final: dict[uuid.UUID, dict] = {}
    presented: set[uuid.UUID] = set()
    for lot in lots:
        if lot.presented_at is not None:
            presented.add(lot.player_id)
        outcome = lot.status if lot.status in ("UNSOLD", "WITHDRAWN") else "NOT_PRESENTED"
        if lot.status == "SOLD":
            outcome = "SOLD"
        previous = final.get(lot.player_id)
        if previous and previous["outcome"] == "SOLD":
            continue
        final[lot.player_id] = {"outcome": outcome, "lot_id": lot.id, "round": lot.round}
    by_lot = {r.lot_id: r for r in results}
    sold_results = [r for r in results if r.outcome == "SOLD"]

    player_rows = []
    for pid, f in final.items():
        r = by_lot.get(f["lot_id"])
        p = players[pid]
        buyer = codes.get(r.franchise_id) if r and r.outcome == "SOLD" else None
        player_rows.append(
            {
                "player_id": str(pid),
                "player_name": p.full_name,
                "role": p.primary_role,
                "country": p.country,
                "is_overseas": p.is_overseas,
                "outcome": f["outcome"],
                "franchise_code": buyer.code if buyer else None,
                "price_paise": r.price_paise if r and r.outcome == "SOLD" else None,
                "round": f["round"],
                "decided_at": r.created_at if r else None,
            }
        )
    player_rows.sort(
        key=lambda x: (x["decided_at"] is None, x["decided_at"] or 0, x["player_name"])
    )

    seats = {
        s.franchise_id: s
        for s in db.scalars(
            select(AuctionParticipant).where(AuctionParticipant.auction_id == auction.id)
        )
    }
    names = {
        u.id: u.display_name
        for u in db.scalars(
            select(User).where(User.id.in_([s.user_id for s in seats.values() if s.user_id]))
        )
    }
    squads: dict[uuid.UUID, list[dict]] = {}
    for e in entries:
        p = players[e.player_id]
        squads.setdefault(e.franchise_id, []).append(
            {
                "player_id": str(e.player_id),
                "player_name": p.full_name,
                "role": p.primary_role,
                "country": p.country,
                "is_overseas": e.is_overseas,
                "source": e.source,
                "price_paise": e.price_paise,
            }
        )
    balances = db.scalars(
        select(AuctionFranchiseBalance).where(AuctionFranchiseBalance.auction_id == auction.id)
    ).all()
    franchise_rows = []
    for b in sorted(balances, key=lambda b: codes[b.franchise_id].code):
        squad = squads.get(b.franchise_id, [])
        seat = seats[b.franchise_id]
        bought = [p for p in squad if p["source"] == "AUCTION"]
        franchise_rows.append(
            {
                "franchise_code": codes[b.franchise_id].code,
                "franchise_name": codes[b.franchise_id].name,
                "controller": {
                    "participant_type": seat.participant_type,
                    "display_name": names.get(seat.user_id) if seat.user_id else None,
                },
                "starting_purse_paise": b.starting_purse_paise,
                "spent_paise": b.spent_paise,
                "remaining_purse_paise": b.remaining_purse_paise,
                "retained_count": b.retained_count,
                "purchased_count": len(bought),
                "squad_count": b.squad_count,
                "overseas_count": b.overseas_count,
                "role_distribution": {
                    role: n
                    for role, n in sorted(Counter(p["role"] or "UNKNOWN" for p in squad).items())
                },
                "purchased_players": bought,
                "squad": squad,
                "validation": validate_squad(rules, b, squad),
            }
        )

    # Integrity across franchises: every sale is reflected exactly once in one squad.
    bought_entries = [e for e in entries if e.source == "AUCTION"]
    owners = Counter(e.player_id for e in entries)
    sale_keys = {(r.player_id, r.franchise_id, r.price_paise) for r in sold_results}
    entry_keys = {(e.player_id, e.franchise_id, e.price_paise) for e in bought_entries}
    integrity = {
        "sales_match_squads": sale_keys == entry_keys and len(sold_results) == len(bought_entries),
        "single_ownership": all(n == 1 for n in owners.values()),
        # Only sold players may have a purchased squad entry; unsold and withdrawn never do.
        "unsold_not_in_squads": {e.player_id for e in bought_entries}
        <= {r.player_id for r in sold_results},
    }
    outcomes = Counter(row["outcome"] for row in player_rows)
    unverified = sorted(k for k, s in rules.status.items() if s not in VERIFIED_STATUSES)
    return {
        "summary": {
            "auction_id": str(auction.id),
            "name": auction.name,
            "season_year": auction.season_year,
            "room_mode": auction.mode,
            "rule_mode": auction.rule_mode,
            "ruleset_code": ruleset.code,
            "ruleset_version": ruleset.version,
            "ruleset_verification": ruleset.verification_status,
            "assumption_preset": auction.assumption_preset,
            "simulation_assumptions": sorted(
                k for k, s in rules.status.items() if s == "SIMULATION_ASSUMPTION"
            ),
            "unverified_rules": unverified,
            # Every outcome comes from this game, never from the real IPL auction.
            "result_type": "SIMULATED",
            "status": auction.status,
            "completed_at": auction.ended_at,
            "players_in_pool": len(player_rows),
            "players_presented": len(presented),
            "players_sold": outcomes.get("SOLD", 0),
            "players_unsold": outcomes.get("UNSOLD", 0),
            "players_withdrawn": outcomes.get("WITHDRAWN", 0),
            "players_not_presented": outcomes.get("NOT_PRESENTED", 0),
            "total_expenditure_paise": sum(r.price_paise for r in sold_results),
            "all_squads_valid": all(f["validation"]["status"] == "VALID" for f in franchise_rows),
        },
        "integrity": integrity,
        "franchises": franchise_rows,
        "players": player_rows,
    }
