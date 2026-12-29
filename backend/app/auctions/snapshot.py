"""Authoritative state snapshot used by REST and WebSocket resynchronisation."""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auctions.bidding import max_affordable_bid
from app.auctions.models import (
    Auction,
    AuctionFranchiseBalance,
    AuctionLot,
    AuctionParticipant,
)
from app.auctions.rules import RULESETS
from app.auctions.service import _lot_payload, readiness, rules_of, ruleset_for
from app.catalog.models import Franchise
from app.users.models import User


def build_snapshot(db: Session, auction: Auction, viewer: User, now: datetime) -> dict:
    rules = rules_of(auction)
    ruleset = ruleset_for(auction, db)
    codes = {f.id: (f.code, f.name) for f in db.scalars(select(Franchise))}
    participants = db.scalars(
        select(AuctionParticipant)
        .where(AuctionParticipant.auction_id == auction.id)
        .order_by(AuctionParticipant.seat_number)
    ).all()
    names = {
        u.id: u.display_name
        for u in db.scalars(
            select(User).where(User.id.in_([p.user_id for p in participants if p.user_id]))
        )
    }
    balances = {
        b.franchise_id: b
        for b in db.scalars(
            select(AuctionFranchiseBalance).where(AuctionFranchiseBalance.auction_id == auction.id)
        )
    }
    me = next((p for p in participants if p.user_id == viewer.id), None)
    is_host = auction.host_user_id == viewer.id or viewer.role == "admin"
    counts = dict(
        db.execute(
            select(AuctionLot.status, func.count())
            .where(AuctionLot.auction_id == auction.id)
            .group_by(AuctionLot.status)
        ).all()
    )
    current = db.get(AuctionLot, auction.current_lot_id) if auction.current_lot_id else None

    def seat(p: AuctionParticipant) -> dict:
        b = balances.get(p.franchise_id)
        code, name = codes[p.franchise_id]
        return {
            "seat": p.seat_number,
            "franchise_code": code,
            "franchise_name": name,
            "participant_type": p.participant_type,
            "display_name": names.get(p.user_id) if p.user_id else None,
            "is_you": me is not None and p.id == me.id,
            "balance": None
            if b is None
            else {
                "total_purse_paise": b.total_purse_paise,
                "retained_spend_paise": b.retained_spend_paise,
                "starting_purse_paise": b.starting_purse_paise,
                "spent_paise": b.spent_paise,
                "remaining_purse_paise": b.remaining_purse_paise,
                "max_affordable_bid_paise": max_affordable_bid(
                    rules, b.remaining_purse_paise, b.squad_count
                ),
                "squad_count": b.squad_count,
                "overseas_count": b.overseas_count,
                "retained_count": b.retained_count,
            },
        }

    definitions = {r.key: r for r in RULESETS[(ruleset.code, ruleset.version)].rules}
    snapshot = {
        "server_time": now.isoformat(),
        "auction": {
            "id": str(auction.id),
            "name": auction.name,
            "season_year": auction.season_year,
            "status": auction.status,
            "paused_from": auction.paused_from,
            "mode": auction.mode,
            "rule_mode": auction.rule_mode,
            "assumption_preset": auction.assumption_preset,
            "historically_accurate": auction.rule_mode == "HISTORICAL",
            # Historical mode means historical rules; outcomes are always produced by this game.
            "result_type": "SIMULATED",
            "round": auction.current_round,
            "version": auction.version,
            "event_sequence": auction.event_sequence,
            "ruleset": {"code": ruleset.code, "version": ruleset.version},
        },
        "rules": [
            {
                "rule_id": d.rule_id,
                "key": key,
                "value": rules.values.get(key),
                "status": rules.status[key],
                "description": d.description,
                "source_url": d.source_url,
                "unit": d.unit,
                "effective_season": d.effective_season,
                "essential": d.essential,
                "officially_confirmed": rules.status[key] in ("OFFICIAL", "OFFICIAL_DERIVED"),
            }
            for key, d in definitions.items()
        ],
        "current_lot": _lot_payload(db, current, rules) if current else None,
        "lots": {"total": sum(counts.values()), **{k.lower(): v for k, v in counts.items()}},
        "participants": [seat(p) for p in participants],
        "you": {
            "is_host": is_host,
            "seat": me.seat_number if me else None,
            "franchise_code": codes[me.franchise_id][0] if me else None,
        },
    }
    if is_host:
        snapshot["join_code"] = auction.join_code
        if auction.status in ("CREATED", "CONFIGURING"):
            snapshot["readiness"] = [c.__dict__ for c in readiness(db, auction)]
    return snapshot
