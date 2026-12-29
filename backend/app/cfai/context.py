"""Read-only bridge from auction database state to CFAI engine inputs. Never writes."""

import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auctions.models import Auction, AuctionFranchiseBalance, AuctionLot, AuctionSquadEntry
from app.auctions.rules import EffectiveRules
from app.catalog.models import HistoricalAuctionEvent, Player, PlayerAuctionRecord
from app.cfai.engine import (
    DEFAULT_CONFIG,
    Decision,
    FranchiseState,
    LotState,
    PlayerProfile,
    ValuationConfig,
    decide,
)
from app.core.errors import AppError


def age_on(born: date | None, on: date | None) -> int | None:
    """Whole years on a date, or None when either date is missing. Never estimated."""
    if born is None or on is None:
        return None
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


def decide_for_franchise(
    db: Session,
    auction_id: uuid.UUID,
    franchise_id: uuid.UUID,
    config: ValuationConfig = DEFAULT_CONFIG,
) -> Decision:
    """Decision for one franchise on the auction's current lot, from committed state."""
    auction = db.get(Auction, auction_id)
    if auction is None:
        raise AppError("AUCTION_NOT_FOUND", "Auction not found", 404)
    rules = EffectiveRules.from_json(auction.effective_rules)
    lot = db.get(AuctionLot, auction.current_lot_id) if auction.current_lot_id else None
    if lot is None:
        empty = PlayerProfile("", None, None, None, None)
        franchise = FranchiseState(str(franchise_id), 0, 0, 0)
        return decide(rules, empty, franchise, LotState(auction.status, "NONE", None, None), config)

    balance = db.scalar(
        select(AuctionFranchiseBalance).where(
            AuctionFranchiseBalance.auction_id == auction_id,
            AuctionFranchiseBalance.franchise_id == franchise_id,
        )
    )
    if balance is None:
        raise AppError("FRANCHISE_NOT_IN_AUCTION", "Franchise is not in this auction", 404)
    roles = db.scalars(
        select(Player.primary_role)
        .join(AuctionSquadEntry, AuctionSquadEntry.player_id == Player.id)
        .where(
            AuctionSquadEntry.auction_id == auction_id,
            AuctionSquadEntry.franchise_id == franchise_id,
        )
        .order_by(AuctionSquadEntry.player_id)
    ).all()
    player = db.get(Player, lot.player_id)
    record = db.get(PlayerAuctionRecord, lot.player_auction_record_id)
    event = db.get(HistoricalAuctionEvent, lot.historical_event_id)
    profile = PlayerProfile(
        player_id=str(lot.player_id),
        primary_role=player.primary_role if player else None,
        capped_status=record.capped_status if record else None,
        # The lot's flag is what the bid validator enforces, so the AI uses the same one.
        is_overseas=lot.is_overseas,
        reserve_price_paise=lot.reserve_price_paise,
        age_years=age_on(
            player.date_of_birth if player else None, event.held_on if event else None
        ),
    )
    franchise = FranchiseState(
        franchise_id=str(franchise_id),
        remaining_purse_paise=balance.remaining_purse_paise,
        squad_count=balance.squad_count,
        overseas_count=balance.overseas_count,
        squad_roles=tuple(roles),
    )
    lot_state = LotState(
        auction_status=auction.status,
        lot_status=lot.status,
        current_bid_paise=lot.current_bid_paise,
        leading_franchise_id=str(lot.leading_franchise_id) if lot.leading_franchise_id else None,
    )
    return decide(rules, profile, franchise, lot_state, config)
