"""Bid validation. Pure functions over already-locked rows; no database writes here.

The same validator will serve human and AI bids (Phase 4): no participant type bypasses it.
"""

from dataclasses import dataclass
from datetime import datetime

from app.auctions.rules import EffectiveRules, next_bid_amount
from app.core.errors import AppError


class BidRejected(AppError):
    def __init__(self, code: str, message: str, status_code: int = 409) -> None:
        super().__init__(code, message, status_code)


@dataclass(frozen=True)
class BidContext:
    auction_status: str
    current_lot_id: object
    lot_id: object
    lot_status: str
    lot_version: int
    lot_deadline: datetime | None
    lot_is_overseas: bool
    reserve_paise: int
    current_bid_paise: int | None
    leading_franchise_id: object
    bidder_franchise_id: object
    squad_count: int
    overseas_count: int
    remaining_purse_paise: int
    amount_paise: int
    expected_lot_version: int
    now: datetime


def max_affordable_bid(rules: EffectiveRules, remaining: int, squad_count: int) -> int:
    """Largest bid that still leaves enough purse to reach the minimum squad, if configured."""
    squad_min = rules.get("squad_min")
    reserve_per_slot = rules.get("purse_reserve_per_open_slot")
    if not squad_min or not reserve_per_slot:
        return remaining
    slots_after_this = max(0, squad_min - (squad_count + 1))
    return max(0, remaining - slots_after_this * reserve_per_slot)


def validate_bid(rules: EffectiveRules, ctx: BidContext) -> int:
    """Return the accepted amount or raise BidRejected with a stable reason code."""
    if ctx.auction_status != "BIDDING_OPEN":
        raise BidRejected("AUCTION_NOT_ACCEPTING_BIDS", "Bidding is not open")
    if ctx.current_lot_id != ctx.lot_id or ctx.lot_status != "BIDDING":
        raise BidRejected("LOT_NOT_OPEN", "This player is not open for bidding")
    if ctx.lot_deadline is None or ctx.now >= ctx.lot_deadline:
        raise BidRejected("BIDDING_CLOSED", "The bidding clock has expired")
    if ctx.expected_lot_version != ctx.lot_version:
        raise BidRejected("STALE_STATE", "The lot has changed. Refresh and bid again")
    if ctx.leading_franchise_id is not None and ctx.leading_franchise_id == ctx.bidder_franchise_id:
        raise BidRejected("ALREADY_LEADING", "Your franchise already holds the highest bid")

    required = next_bid_amount(rules, ctx.current_bid_paise, ctx.reserve_paise)
    if ctx.current_bid_paise is not None and ctx.amount_paise <= ctx.current_bid_paise:
        raise BidRejected("BID_NOT_HIGHER", "Bid must exceed the current highest bid", 422)
    if rules.get("jump_bids_allowed"):
        if ctx.amount_paise < required:
            raise BidRejected("BID_BELOW_INCREMENT", "Bid is below the next legal increment", 422)
    elif ctx.amount_paise != required:
        raise BidRejected(
            "BID_NOT_NEXT_INCREMENT", f"The next legal bid is exactly {required} paise", 422
        )

    if ctx.squad_count >= rules.get("squad_max"):
        raise BidRejected("SQUAD_FULL", "Your squad is at the maximum size")
    if ctx.lot_is_overseas and ctx.overseas_count >= rules.get("overseas_squad_max"):
        raise BidRejected("OVERSEAS_LIMIT_REACHED", "Your overseas quota is full")
    if ctx.amount_paise > max_affordable_bid(rules, ctx.remaining_purse_paise, ctx.squad_count):
        raise BidRejected("INSUFFICIENT_PURSE", "Bid exceeds your maximum affordable amount")
    return ctx.amount_paise
