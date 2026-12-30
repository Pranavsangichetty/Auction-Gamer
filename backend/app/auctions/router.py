"""Auction engine API under /api/v1/auctions.

Host controls (configure, lock, start, present, open, sell, unsold, withdraw, pause, resume,
rounds, complete, cancel) require the auction host or an admin. Bids require a seated human
participant. Reads require membership. Every mutation commits once and then wakes WebSocket
subscribers.
"""

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Path, Query, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select

from app.auctions import service
from app.auctions.models import (
    Auction,
    AuctionBid,
    AuctionBidRejection,
    AuctionEvent,
    AuctionFranchiseBalance,
    AuctionLot,
    AuctionParticipant,
    AuctionResult,
    AuctionSquadEntry,
)
from app.auctions.realtime import TICKET_TTL_SECONDS, hub, issue_ticket
from app.auctions.rules import RULESETS, SIMULATION_PRESETS
from app.auctions.snapshot import build_snapshot
from app.auth.dependencies import CurrentPrincipal, DbSession
from app.catalog.models import Franchise, Player
from app.core.clock import utc_now
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.rate_limit import auth_rate_limiter

router = APIRouter(tags=["auctions"])

RuleMode = Literal["HISTORICAL", "SIMULATION"]
FranchiseCode = Annotated[str, Field(pattern="^[A-Za-z]{2,5}$")]


class CreateAuction(BaseModel):
    """season_year is optional for Phase 3 clients; omitting it keeps the IPL 2026 meaning.

    auction_mode is the Phase 3.1 name for rule_mode. Either may be sent; they must agree.
    """

    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=3, max_length=80)
    season_year: int | None = Field(default=None, ge=2008, le=2100)
    rule_mode: RuleMode | None = None
    auction_mode: RuleMode | None = None
    ruleset_code: str | None = Field(default=None, max_length=64, pattern=r"^[A-Z0-9_]+$")
    ruleset_version: int | None = Field(default=None, ge=1, le=10_000)
    assumption_preset: str | None = Field(default=None, max_length=64)
    rule_overrides: dict[str, Any] = Field(default_factory=dict, max_length=20)
    host_franchise_code: FranchiseCode | None = None
    # HYBRID (2 to 9 humans, AI fills the rest at lock) or MULTIPLAYER (10 humans, no AI).
    # Omitted keeps the Phase 3 behaviour. Solo rooms use POST /auctions/solo.
    room_mode: Literal["HYBRID", "MULTIPLAYER"] | None = None

    @model_validator(mode="after")
    def _one_mode(self) -> "CreateAuction":
        if self.rule_mode and self.auction_mode and self.rule_mode != self.auction_mode:
            raise ValueError("rule_mode and auction_mode disagree")
        return self

    @property
    def mode(self) -> str:
        return self.auction_mode or self.rule_mode or "SIMULATION"


class ConfigureAuction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rule_mode: RuleMode
    assumption_preset: str | None = Field(default=None, max_length=64)
    rule_overrides: dict[str, Any] = Field(default_factory=dict, max_length=20)


class JoinAuction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    join_code: str = Field(min_length=4, max_length=16)
    franchise_code: FranchiseCode


class RoomLookup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    join_code: str = Field(min_length=4, max_length=16, pattern=r"^\s*[A-Za-z0-9]+\s*$")


def _limit_room_code(user_id: uuid.UUID) -> None:
    """Cap room code attempts per user so codes cannot be guessed by brute force."""
    s = get_settings()
    allowed, retry = auth_rate_limiter.hit(
        f"room-code:{user_id}", s.room_code_rate_limit_attempts, s.login_rate_limit_window_seconds
    )
    if not allowed:
        raise AppError(
            "RATE_LIMITED", "Too many room code attempts. Try again later", 429,
            {"Retry-After": str(retry)},
        )  # fmt: skip


@router.post("/auctions/rooms/lookup")
def lookup_room(body: RoomLookup, principal: CurrentPrincipal, db: DbSession):
    """Resolve a shared room code to a seat preview so a signed-in user can pick a seat.

    POST keeps the code out of URLs and access logs. Joining still goes through /join, which
    re-checks the code, the lifecycle and every seat rule under the auction row lock.
    """
    _limit_room_code(principal.user.id)
    return service.room_preview(db, body.join_code)


class TakeSeat(BaseModel):
    model_config = ConfigDict(extra="forbid")
    franchise_code: FranchiseCode


class PresentLot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lot_id: uuid.UUID | None = None


class BidRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount_paise: int = Field(gt=0, le=10**13)
    expected_lot_version: int = Field(ge=0)
    idempotency_key: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")


def _commit(db, auction_id: uuid.UUID) -> None:
    db.commit()
    hub.notify(auction_id)


def _state(db, auction_id: uuid.UUID, principal) -> dict:
    auction = db.get(Auction, auction_id)
    return build_snapshot(db, auction, principal.user, utc_now())


def _member_auction(db, auction_id: uuid.UUID, principal) -> Auction:
    auction = db.get(Auction, auction_id)
    if auction is None:
        raise service._not_found()
    service.require_member(db, auction, principal.user)
    return auction


# Rules ----------------------------------------------------------------------------------------


@router.get("/auction-rulesets")
def list_rulesets(_: CurrentPrincipal):
    return {
        "rulesets": [r.as_json() | {"sha256": r.sha256()} for r in RULESETS.values()],
        "simulation_presets": {
            name: {"values": values, "status": "SIMULATION_ASSUMPTION", "owner_approved": False}
            for name, values in SIMULATION_PRESETS.items()
        },
    }


# Creation, configuration, seats ----------------------------------------------------------------


@router.post("/auctions", status_code=status.HTTP_201_CREATED)
def create_auction(body: CreateAuction, principal: CurrentPrincipal, db: DbSession):
    auction = service.create_auction(
        db,
        principal.user,
        body.name,
        body.mode,
        body.assumption_preset,
        body.rule_overrides,
        body.host_franchise_code,
        utc_now(),
        season_year=body.season_year,
        ruleset_code=body.ruleset_code,
        ruleset_version=body.ruleset_version,
        room_mode=body.room_mode,
    )
    _commit(db, auction.id)
    return _state(db, auction.id, principal)


class CreateSoloAuction(BaseModel):
    """One human franchise (the caller) against the other nine as AI."""

    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=3, max_length=80)
    franchise_code: FranchiseCode
    season_year: int | None = Field(default=None, ge=2008, le=2100)
    rule_mode: RuleMode = "SIMULATION"
    ruleset_code: str | None = Field(default=None, max_length=64, pattern=r"^[A-Z0-9_]+$")
    ruleset_version: int | None = Field(default=None, ge=1, le=10_000)
    assumption_preset: str | None = Field(default=None, max_length=64)
    rule_overrides: dict[str, Any] = Field(default_factory=dict, max_length=20)
    # Optional AI franchise code to CFAI personality; omitted seats keep the seat default.
    personalities: dict[FranchiseCode, Annotated[str, Field(pattern="^[A-Z_]{3,64}$")]] = Field(
        default_factory=dict, max_length=9
    )


@router.post("/auctions/solo", status_code=status.HTTP_201_CREATED)
def create_solo(body: CreateSoloAuction, principal: CurrentPrincipal, db: DbSession):
    from app.auctions import solo

    auction = solo.create_solo_auction(
        db,
        principal.user,
        body.name,
        body.franchise_code,
        utc_now(),
        season_year=body.season_year,
        rule_mode=body.rule_mode,
        assumption_preset=body.assumption_preset,
        rule_overrides=body.rule_overrides,
        ruleset_code=body.ruleset_code,
        ruleset_version=body.ruleset_version,
        personalities={k.upper(): v for k, v in body.personalities.items()},
    )
    _commit(db, auction.id)
    return _state(db, auction.id, principal) | {
        "ai_seats": solo.solo_summary(db, auction.id, principal.user)
    }


@router.get("/auctions")
def my_auctions(principal: CurrentPrincipal, db: DbSession):
    seated = select(AuctionParticipant.auction_id).where(
        AuctionParticipant.user_id == principal.user.id
    )
    rows = db.scalars(
        select(Auction)
        .where((Auction.host_user_id == principal.user.id) | Auction.id.in_(seated))
        .order_by(Auction.created_at.desc())
        .limit(50)
    ).all()
    return [
        {
            "id": str(a.id),
            "name": a.name,
            "status": a.status,
            "mode": a.mode,
            "rule_mode": a.rule_mode,
            "is_host": a.host_user_id == principal.user.id,
            "created_at": a.created_at,
        }
        for a in rows
    ]


@router.put("/auctions/{auction_id}/configuration")
def configure(
    auction_id: uuid.UUID, body: ConfigureAuction, principal: CurrentPrincipal, db: DbSession
):
    service.configure(
        db,
        auction_id,
        principal.user,
        body.rule_mode,
        body.assumption_preset,
        body.rule_overrides,
        utc_now(),
    )
    _commit(db, auction_id)
    return _state(db, auction_id, principal)


@router.post("/auctions/{auction_id}/join", status_code=status.HTTP_201_CREATED)
def join(auction_id: uuid.UUID, body: JoinAuction, principal: CurrentPrincipal, db: DbSession):
    _limit_room_code(principal.user.id)
    service.join(db, auction_id, principal.user, body.join_code, body.franchise_code, utc_now())
    _commit(db, auction_id)
    return _state(db, auction_id, principal)


@router.post("/auctions/{auction_id}/participants/host-seat", status_code=status.HTTP_201_CREATED)
def host_seat(auction_id: uuid.UUID, body: TakeSeat, principal: CurrentPrincipal, db: DbSession):
    service.host_take_seat(db, auction_id, principal.user, body.franchise_code, utc_now())
    _commit(db, auction_id)
    return _state(db, auction_id, principal)


@router.post("/auctions/{auction_id}/participants/fill-ai")
def fill_ai(auction_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession):
    service.fill_with_ai(db, auction_id, principal.user, utc_now())
    _commit(db, auction_id)
    return _state(db, auction_id, principal)


@router.delete("/auctions/{auction_id}/participants/{seat}")
def remove_participant(
    auction_id: uuid.UUID,
    seat: Annotated[int, Path(ge=1, le=10)],
    principal: CurrentPrincipal,
    db: DbSession,
):
    service.remove_participant(db, auction_id, principal.user, seat, utc_now())
    _commit(db, auction_id)
    return {"status": "removed"}


@router.get("/auctions/{auction_id}/readiness")
def readiness(auction_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession):
    auction = _member_auction(db, auction_id, principal)
    checks = service.readiness(db, auction)
    return {
        "ready": all(c.ok for c in checks),
        "status": auction.status,
        "checks": [c.__dict__ for c in checks],
    }


# Host lifecycle controls -------------------------------------------------------------------------


def _control(name: str):
    action = getattr(service, name)

    def endpoint(auction_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession):
        action(db, auction_id, principal.user, utc_now())
        _commit(db, auction_id)
        return _state(db, auction_id, principal)

    endpoint.__name__ = f"auction_{name}"
    return endpoint


for _path, _name in [
    ("lock", "lock"),
    ("start", "start"),
    ("pause", "pause"),
    ("resume", "resume"),
    ("complete", "complete"),
    ("cancel", "cancel"),
    ("rounds/next", "start_next_round"),
]:
    router.add_api_route(f"/auctions/{{auction_id}}/{_path}", _control(_name), methods=["POST"])


@router.post("/auctions/{auction_id}/lots/present")
def present(
    auction_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
    body: PresentLot | None = None,
):
    service.present_next(db, auction_id, principal.user, utc_now(), body.lot_id if body else None)
    _commit(db, auction_id)
    return _state(db, auction_id, principal)


@router.post("/auctions/{auction_id}/lots/{lot_id}/open")
def open_bidding(
    auction_id: uuid.UUID, lot_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession
):
    service.open_bidding(db, auction_id, principal.user, lot_id, utc_now())
    _commit(db, auction_id)
    return _state(db, auction_id, principal)


@router.post("/auctions/{auction_id}/lots/{lot_id}/sell")
def sell(auction_id: uuid.UUID, lot_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession):
    service.hammer(db, auction_id, principal.user, lot_id, "sold", utc_now())
    _commit(db, auction_id)
    return _state(db, auction_id, principal)


@router.post("/auctions/{auction_id}/lots/{lot_id}/unsold")
def unsold(auction_id: uuid.UUID, lot_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession):
    service.hammer(db, auction_id, principal.user, lot_id, "unsold", utc_now())
    _commit(db, auction_id)
    return _state(db, auction_id, principal)


@router.post("/auctions/{auction_id}/lots/{lot_id}/withdraw")
def withdraw(auction_id: uuid.UUID, lot_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession):
    service.withdraw(db, auction_id, principal.user, lot_id, utc_now())
    _commit(db, auction_id)
    return _state(db, auction_id, principal)


# Bidding ---------------------------------------------------------------------------------------


@router.post("/auctions/{auction_id}/lots/{lot_id}/bids", status_code=status.HTTP_201_CREATED)
def submit_bid(
    auction_id: uuid.UUID,
    lot_id: uuid.UUID,
    body: BidRequest,
    principal: CurrentPrincipal,
    db: DbSession,
):
    # A rejected bid raises BidRejected after its audit row is written; nothing else changes.
    outcome = service.submit_bid(
        db,
        auction_id,
        principal.user,
        lot_id,
        body.amount_paise,
        body.expected_lot_version,
        body.idempotency_key,
        utc_now(),
    )
    if not outcome.replayed:
        _commit(db, auction_id)
    lot = db.get(AuctionLot, outcome.bid.lot_id)
    return {
        "accepted": True,
        "replayed": outcome.replayed,
        "bid": {
            "id": str(outcome.bid.id),
            "sequence": outcome.bid.sequence,
            "amount_paise": outcome.bid.amount_paise,
            "created_at": outcome.bid.created_at,
        },
        "lot": {
            "id": str(lot.id),
            "version": lot.version,
            "current_bid_paise": lot.current_bid_paise,
            "deadline_at": lot.deadline_at,
        },
    }


# Reads -----------------------------------------------------------------------------------------


@router.get("/auctions/{auction_id}/state")
def state(auction_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession):
    _member_auction(db, auction_id, principal)
    return _state(db, auction_id, principal)


@router.get("/auctions/{auction_id}/bids")
def bids(
    auction_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
    lot_id: uuid.UUID | None = None,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
):
    _member_auction(db, auction_id, principal)
    stmt = (
        select(AuctionBid, Franchise.code, Player.full_name)
        .join(Franchise, Franchise.id == AuctionBid.franchise_id)
        .join(Player, Player.id == AuctionBid.player_id)
        .where(AuctionBid.auction_id == auction_id)
    )
    if lot_id:
        stmt = stmt.where(AuctionBid.lot_id == lot_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.execute(
        stmt.order_by(AuctionBid.created_at.desc(), AuctionBid.sequence.desc())
        .limit(page_size)
        .offset((page - 1) * page_size)
    ).all()
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [
            {
                "id": str(b.id),
                "lot_id": str(b.lot_id),
                "player_id": str(b.player_id),
                "player_name": name,
                "franchise_code": code,
                "participant_type": b.participant_type,
                "amount_paise": b.amount_paise,
                "sequence": b.sequence,
                "created_at": b.created_at,
            }
            for b, code, name in rows
        ],
    }


@router.get("/auctions/{auction_id}/bid-rejections")
def bid_rejections(auction_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession):
    auction = _member_auction(db, auction_id, principal)
    service.require_host(auction, principal.user)
    rows = db.scalars(
        select(AuctionBidRejection)
        .where(AuctionBidRejection.auction_id == auction_id)
        .order_by(AuctionBidRejection.created_at.desc())
        .limit(200)
    ).all()
    return [
        {
            "reason_code": r.reason_code,
            "message": r.message,
            "amount_paise": r.amount_paise,
            "lot_id": str(r.lot_id) if r.lot_id else None,
            "created_at": r.created_at,
        }
        for r in rows
    ]


@router.get("/auctions/{auction_id}/results")
def results(auction_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession):
    auction = _member_auction(db, auction_id, principal)
    rows = db.execute(
        select(AuctionResult, Player.full_name, Franchise.code)
        .join(Player, Player.id == AuctionResult.player_id)
        .outerjoin(Franchise, Franchise.id == AuctionResult.franchise_id)
        .where(AuctionResult.auction_id == auction_id)
        .order_by(AuctionResult.created_at)
    ).all()
    codes = {f.id: f.code for f in db.scalars(select(Franchise))}
    squads = {}
    for e in db.scalars(
        select(AuctionSquadEntry).where(AuctionSquadEntry.auction_id == auction_id)
    ):
        squads.setdefault(codes[e.franchise_id], []).append(
            {
                "player_id": str(e.player_id),
                "source": e.source,
                "price_paise": e.price_paise,
                "is_overseas": e.is_overseas,
            }
        )
    balances = db.scalars(
        select(AuctionFranchiseBalance).where(AuctionFranchiseBalance.auction_id == auction_id)
    )
    return {
        # Every outcome below comes from this game, not from the real IPL auction.
        "season_year": auction.season_year,
        "result_type": "SIMULATED",
        "rule_mode": auction.rule_mode,
        "results": [
            {
                "player_id": str(r.player_id),
                "player_name": name,
                "outcome": r.outcome,
                "franchise_code": code,
                "price_paise": r.price_paise,
                "decided_by": r.decided_by,
                "lot_id": str(r.lot_id),
                # Lets a refreshed or reconnected client rebuild its result history in order.
                "decided_at": r.created_at,
            }
            for r, name, code in rows
        ],
        "franchises": [
            {
                "franchise_code": codes[b.franchise_id],
                "starting_purse_paise": b.starting_purse_paise,
                "spent_paise": b.spent_paise,
                "remaining_purse_paise": b.remaining_purse_paise,
                "squad_count": b.squad_count,
                "overseas_count": b.overseas_count,
                "squad": squads.get(codes[b.franchise_id], []),
            }
            for b in balances
        ],
    }


@router.get("/auctions/{auction_id}/final-results")
def final_results(auction_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession):
    """Final squads, validation and per-player outcomes. Members only, completed auctions only."""
    from app.auctions.final_results import build_final_results

    return build_final_results(db, _member_auction(db, auction_id, principal))


@router.get("/auctions/{auction_id}/events")
def events(
    auction_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
    after: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
):
    _member_auction(db, auction_id, principal)
    rows = db.scalars(
        select(AuctionEvent)
        .where(AuctionEvent.auction_id == auction_id, AuctionEvent.sequence > after)
        .order_by(AuctionEvent.sequence)
        .limit(limit)
    ).all()
    return [
        {
            "sequence": e.sequence,
            "event_type": e.event_type,
            "payload": e.payload,
            "occurred_at": e.created_at,
        }
        for e in rows
    ]


@router.post("/auctions/{auction_id}/ws-ticket")
def ws_ticket(auction_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession):
    _member_auction(db, auction_id, principal)
    return {
        "ticket": issue_ticket(
            principal.user.id, principal.session_family_id, auction_id, utc_now()
        ),
        "expires_in": TICKET_TTL_SECONDS,
        "url": f"/api/v1/auctions/{auction_id}/ws",
    }
