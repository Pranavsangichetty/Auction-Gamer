"""Solo Auction Mode (Phase 6A): one human host against nine CFAI franchises.

This composes the existing auction service in one transaction. It adds no second engine:
- create_auction validates the season, its data, the ruleset and any labelled assumptions
  and seats the host on the chosen franchise;
- fill_with_ai seats every other franchise of that season as AI;
- AI personalities use the existing CFAI codes, set explicitly or left to the seat default.

The auction is marked SOLO at creation, so its seats can never change. Everything after
creation (lock, start, lots, bids, AI bidding and results) is the existing lifecycle.
"""

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auctions import service
from app.auctions.models import Auction, AuctionParticipant
from app.catalog.models import Franchise
from app.cfai.personalities import PERSONALITIES
from app.core.errors import AppError
from app.users.models import User

SEATS = 10
AI_SEATS = SEATS - 1


def create_solo_auction(
    db: Session,
    host: User,
    name: str,
    franchise_code: str,
    now: datetime,
    season_year: int | None = None,
    rule_mode: str = "SIMULATION",
    assumption_preset: str | None = None,
    rule_overrides: dict | None = None,
    ruleset_code: str | None = None,
    ruleset_version: int | None = None,
    personalities: dict[str, str] | None = None,
) -> Auction:
    """Create a ready-to-lock Solo auction. The caller commits."""
    chosen = (personalities or {}).copy()
    host_code = franchise_code.upper()
    bad = sorted(v for v in chosen.values() if v not in PERSONALITIES)
    if bad:
        raise AppError("UNKNOWN_PERSONALITY", f"Unknown personalities: {bad}", 422)
    if host_code in chosen:
        raise AppError(
            "HUMAN_SEAT_HAS_NO_PERSONALITY", f"{host_code} is your franchise, not an AI seat", 422
        )

    auction = service.create_auction(
        db,
        host,
        name,
        rule_mode,
        assumption_preset,
        rule_overrides or {},
        host_code,
        now,
        season_year=season_year,
        ruleset_code=ruleset_code,
        ruleset_version=ruleset_version,
    )
    # A Solo auction must be playable as created: refuse rather than wait for lock to fail.
    rules = service.rules_of(auction)
    missing = rules.missing_essential(service.ruleset_for(auction, db))
    if missing:
        raise AppError(
            "RULES_INCOMPLETE",
            "Select a simulation assumption preset or supply rule_overrides for: "
            + ", ".join(missing),
            422,
        )
    auction.mode = "SOLO"
    service.fill_with_ai(db, auction.id, host, now)

    seats = db.scalars(
        select(AuctionParticipant)
        .where(AuctionParticipant.auction_id == auction.id)
        .order_by(AuctionParticipant.seat_number)
    ).all()
    humans = [p for p in seats if p.participant_type == "HUMAN"]
    ai = [p for p in seats if p.participant_type == "AI"]
    if len(seats) != SEATS or len(humans) != 1 or len(ai) != AI_SEATS:
        raise AppError(
            "SOLO_SEATS_UNAVAILABLE",
            f"IPL {auction.season_year} does not have {SEATS} franchises to seat",
            409,
        )

    codes = {p.id: db.get(Franchise, p.franchise_id).code for p in ai}
    unknown = sorted(set(chosen) - set(codes.values()))
    if unknown:
        raise AppError("UNKNOWN_FRANCHISE", f"Not AI franchises in this auction: {unknown}", 422)
    for p in ai:
        p.ai_profile_code = chosen.get(codes[p.id])  # None keeps the existing seat default

    failed = [c for c in service.readiness(db, auction) if not c.ok]
    if failed:
        raise AppError("NOT_READY", "; ".join(f"{c.name}: {c.detail}" for c in failed), 409)
    db.flush()
    return auction


def solo_summary(db: Session, auction_id: uuid.UUID, host: User) -> dict:
    """Host view of the seats; AI maximum bids and valuations are never included."""
    from app.cfai.management import list_ai_seats

    return list_ai_seats(db, auction_id, host)
