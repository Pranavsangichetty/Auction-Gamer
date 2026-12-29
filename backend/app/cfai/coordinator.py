"""AI bidding coordinator: connects CFAI decisions to AI seats through the normal bid path.

It runs on the clock leaseholder after expired lots are closed, so human requests never wait
for it and the API path is unchanged. For each auction with an open lot it:

1. locks the auction row (the same lock every human bid takes), so state cannot move under it;
2. evaluates AI seats in a fixed rotation that starts after the current leader;
3. records each evaluation in cfai_decisions, unique per seat, lot and lot version;
4. submits the first BID through service.submit_bid, the authoritative validator, with an
   idempotency key derived from the lot version, and stops for this tick.

Every accepted bid bumps the lot version, so the next tick re-evaluates every AI seat, which is
how AI franchises respond to the lot opening, to human bids and to each other. A second
coordinator on the same state fails on the unique key or the idempotency key; neither can
produce a second decision or bid.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auctions import service
from app.auctions.bidding import BidRejected
from app.auctions.models import Auction, AuctionLot, AuctionParticipant
from app.cfai.context import decide_for_franchise
from app.cfai.engine import BID, PASS, Decision
from app.cfai.models import CfaiDecision
from app.cfai.personalities import personality_for
from app.core.errors import AppError

logger = logging.getLogger(__name__)

PROFILE_UNKNOWN = "PROFILE_UNKNOWN"
ACCEPTED = "ACCEPTED"


@dataclass(frozen=True)
class TickResult:
    auction_id: uuid.UUID
    decisions: int
    bid_participant_id: uuid.UUID | None
    bid_outcome: str | None


def idempotency_key(lot: AuctionLot) -> str:
    return f"cfai:{lot.id.hex}:{lot.version}"


def _rotation(
    seats: list[AuctionParticipant], leader_id, lot_number: int = 0
) -> list[AuctionParticipant]:
    """AI seats in seat order, starting after the leading seat. Deterministic.

    With no leader the start rotates with the lot number, so no seat always moves first.
    """
    seats = sorted(seats, key=lambda p: p.seat_number)
    if not seats:
        return seats
    leader = next((p for p in seats if p.id == leader_id), None)
    i = seats.index(leader) + 1 if leader is not None else lot_number % len(seats)
    return seats[i:] + seats[:i]


def _row(auction_id, lot_id, version, participant_id, profile, decision: Decision, now):
    return CfaiDecision(
        auction_id=auction_id,
        lot_id=lot_id,
        participant_id=participant_id,
        lot_version=version,
        profile_code=profile,
        action=decision.action,
        amount_paise=decision.amount_paise,
        max_justified_bid_paise=decision.max_justified_bid_paise,
        valuation_paise=decision.valuation_paise,
        reason_codes=list(decision.reason_codes),
        details=decision.details,
        created_at=now,
    )


def run_for_auction(db: Session, auction_id: uuid.UUID, now: datetime) -> TickResult:
    """One coordinator pass for one auction. Commits its own transaction."""
    auction = service.lock_auction(db, auction_id)
    lot = db.get(AuctionLot, auction.current_lot_id) if auction.current_lot_id else None
    if (
        auction.status != "BIDDING_OPEN"
        or lot is None
        or lot.status != "BIDDING"
        or lot.deadline_at is None
        or now >= lot.deadline_at
    ):
        db.rollback()
        return TickResult(auction_id, 0, None, None)

    lot_id, version = lot.id, lot.version
    decided = set(
        db.scalars(
            select(CfaiDecision.participant_id).where(
                CfaiDecision.lot_id == lot_id, CfaiDecision.lot_version == version
            )
        )
    )
    seats = db.scalars(
        select(AuctionParticipant).where(
            AuctionParticipant.auction_id == auction_id,
            AuctionParticipant.participant_type == "AI",
        )
    ).all()
    count = 0
    for seat in _rotation(list(seats), lot.leading_participant_id, lot.lot_number):
        if seat.id in decided:
            continue
        config = personality_for(seat.ai_profile_code, seat.seat_number)
        if config is None:
            profile = seat.ai_profile_code
            decision = Decision(PASS, None, 0, 0, (PROFILE_UNKNOWN,), {"profile": profile})
        else:
            profile = config.code
            decision = decide_for_franchise(db, auction_id, seat.franchise_id, config)
        row = _row(auction_id, lot_id, version, seat.id, profile, decision, now)
        db.add(row)
        db.flush()  # the unique key rejects a concurrent duplicate here
        count += 1
        if decision.action != BID:
            continue
        seat_id = seat.id
        try:
            outcome = service.submit_bid(
                db,
                auction_id,
                None,
                lot_id,
                decision.amount_paise,
                version,
                idempotency_key(lot),
                now,
                participant_override=seat,
            )
        except BidRejected as exc:
            # submit_bid rolled back and logged the rejection; keep the explanation too.
            rejected = _row(auction_id, lot_id, version, seat_id, profile, decision, now)
            rejected.bid_outcome = exc.code
            db.add(rejected)
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
            return TickResult(auction_id, count, seat_id, exc.code)
        row.bid_outcome, row.bid_id = ACCEPTED, outcome.bid.id
        db.commit()
        return TickResult(auction_id, count, seat_id, ACCEPTED)
    db.commit()
    return TickResult(auction_id, count, None, None)


def run_tick(db: Session, now: datetime) -> list[TickResult]:
    """One pass over every auction with an open lot. Safe to run concurrently."""
    open_ids = db.scalars(
        select(Auction.id)
        .join(AuctionLot, AuctionLot.id == Auction.current_lot_id)
        .where(
            Auction.status == "BIDDING_OPEN",
            AuctionLot.status == "BIDDING",
            AuctionLot.deadline_at > now,
        )
        .order_by(Auction.id)
    ).all()
    db.rollback()
    results = []
    for auction_id in open_ids:
        try:
            results.append(run_for_auction(db, auction_id, now))
        except IntegrityError:
            db.rollback()  # another coordinator decided this state first
        except AppError:
            db.rollback()
        except Exception:
            db.rollback()
            logger.exception("CFAI coordinator failed for auction %s", auction_id)
    return results
