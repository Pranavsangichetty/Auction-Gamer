"""Host-only AI management: personality assignment and the private CFAI decision history.

Authorization mirrors the auction router. Non-members get 404 so auction ids cannot be probed,
and members who are not the host or an admin get 403. Nothing here is emitted as an auction
event or added to snapshots, so maximum bids and valuations never reach ordinary players.
"""

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auctions import lifecycle, service
from app.auctions.models import Auction, AuctionLot, AuctionParticipant
from app.catalog.models import Franchise, Player
from app.cfai.models import CfaiDecision
from app.cfai.personalities import PERSONALITIES, PERSONALITY_ORDER, personality_for
from app.core.errors import AppError
from app.users.models import User


def _host_auction(db: Session, auction_id: uuid.UUID, user: User, lock: bool = False) -> Auction:
    auction = service.lock_auction(db, auction_id) if lock else db.get(Auction, auction_id)
    if auction is None:
        raise service._not_found()
    service.require_member(db, auction, user)  # 404 for outsiders
    service.require_host(auction, user)  # 403 for seated players
    return auction


def _seat_view(db: Session, p: AuctionParticipant) -> dict:
    config = (
        personality_for(p.ai_profile_code, p.seat_number) if p.participant_type == "AI" else None
    )
    return {
        "seat": p.seat_number,
        "franchise_code": db.get(Franchise, p.franchise_id).code,
        "participant_type": p.participant_type,
        "personality": config.code if config else None,
        "personality_source": (
            None
            if p.participant_type != "AI"
            else ("ASSIGNED" if p.ai_profile_code else "SEAT_DEFAULT")
        ),
    }


def list_ai_seats(db: Session, auction_id: uuid.UUID, user: User) -> dict:
    auction = _host_auction(db, auction_id, user)
    seats = db.scalars(
        select(AuctionParticipant)
        .where(AuctionParticipant.auction_id == auction.id)
        .order_by(AuctionParticipant.seat_number)
    ).all()
    return {
        "personalities": list(PERSONALITY_ORDER),
        "assignable": auction.status in lifecycle.PRE_LOCK,
        "seats": [_seat_view(db, p) for p in seats],
    }


def assign_personality(
    db: Session, auction_id: uuid.UUID, user: User, seat: int, profile_code: str | None
) -> dict:
    """Set or clear (None restores the seat default) an AI seat's personality before lock."""
    auction = _host_auction(db, auction_id, user, lock=True)
    if auction.status not in lifecycle.PRE_LOCK:
        raise AppError(
            "AUCTION_LOCKED", "AI personalities cannot change after the auction locks", 409
        )
    if profile_code is not None and profile_code not in PERSONALITIES:
        raise AppError("UNKNOWN_PERSONALITY", f"Unknown personality '{profile_code}'", 422)
    participant = db.scalar(
        select(AuctionParticipant).where(
            AuctionParticipant.auction_id == auction.id, AuctionParticipant.seat_number == seat
        )
    )
    if participant is None:
        raise AppError("NOT_FOUND", "Seat not found", 404)
    if participant.participant_type != "AI":
        raise AppError("NOT_AI_SEAT", "Only AI-controlled seats have a personality", 422)
    participant.ai_profile_code = profile_code
    db.flush()
    return _seat_view(db, participant)


def decision_history(
    db: Session,
    auction_id: uuid.UUID,
    user: User,
    limit: int,
    before: datetime | None = None,
) -> dict:
    """Newest first. Host and admin only, so it may carry maximum bids and valuations."""
    auction = _host_auction(db, auction_id, user)
    query = (
        select(CfaiDecision, AuctionParticipant, Franchise, AuctionLot, Player)
        .join(AuctionParticipant, AuctionParticipant.id == CfaiDecision.participant_id)
        .join(Franchise, Franchise.id == AuctionParticipant.franchise_id)
        .join(AuctionLot, AuctionLot.id == CfaiDecision.lot_id)
        .join(Player, Player.id == AuctionLot.player_id)
        .where(CfaiDecision.auction_id == auction.id)
        .order_by(CfaiDecision.created_at.desc(), CfaiDecision.lot_version.desc(), CfaiDecision.id)
        .limit(limit)
    )
    if before is not None:
        query = query.where(CfaiDecision.created_at < before)
    rows = db.execute(query).all()
    return {
        "decisions": [
            {
                "id": str(d.id),
                "decided_at": d.created_at,
                "seat": p.seat_number,
                "franchise_code": f.code,
                "personality": d.profile_code,
                "lot_number": lot.lot_number,
                "lot_version": d.lot_version,
                "player_id": str(player.id),
                "player_name": player.full_name,
                "action": d.action,
                "amount_paise": d.amount_paise,
                "bid_outcome": d.bid_outcome,
                "reason_codes": d.reason_codes,
                # Host and admin only: never present in snapshots, events or player APIs.
                "max_justified_bid_paise": d.max_justified_bid_paise,
                "valuation_paise": d.valuation_paise,
            }
            for d, p, f, lot, player in rows
        ]
    }
